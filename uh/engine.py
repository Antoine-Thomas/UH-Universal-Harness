"""Le moteur local : le démarrer, le surveiller, l'arrêter.

Le produit ne demande plus d'ouvrir un PowerShell. Trois gestes, chacun un clic :

* **démarrer** — ``llama-server`` est lancé en enfant du processus UH, sans
  console (``CREATE_NO_WINDOW``), sa sortie redirigée vers ``$UH_HOME/engine.log``
  et son pid enregistré, pour que le ``uh web`` suivant puisse l'arrêter ;
* **arrêter** — le processus est terminé proprement (``terminate()`` puis
  ``kill()`` après un délai), et seulement s'il est bien le nôtre : le pid
  enregistré est vérifié sur sa ligne de commande, un pid recyclé ne coûte
  jamais un programme sans rapport ; un serveur lancé à la main sur le port 8000
  est arrêté seulement si son image est ``llama-server`` ;
* **libérer la VRAM** — Ollama se décharge par son API (``keep_alive: 0``), jamais
  par un ``taskkill /F`` qui répond « Accès refusé » sur un service Windows.

Ce module ne devine rien : un port qui répond n'est pas forcément notre enfant,
et la VRAM utilisée est lue sur la carte (``nvidia-smi``), pas déduite. Quand le
processus est parti mais que la carte affiche encore la mémoire, c'est le cache
WDDM de Windows : la phrase le dit, et un redémarrage est la seule sortie.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

import httpx

from .config import uh_home

#: Port par défaut de ``llama-server``, et celui d'Ollama.
LLAMA_PORT = 8000
OLLAMA_PORT = 11434
LLAMA_URL = f"http://127.0.0.1:{LLAMA_PORT}"
OLLAMA_URL = f"http://127.0.0.1:{OLLAMA_PORT}"

#: Le binaire et le modèle ne se devinent pas : deux variables, et le bouton
#: s'active quand les deux pointent vers un fichier qui existe.
BINARY_ENV = "UH_LLAMA_BINARY"
MODEL_ENV = "UH_LLAMA_MODEL"
ARGS_ENV = "UH_LLAMA_ARGS"
URL_ENV = "UH_LLAMA_URL"

#: Un service local qui met 2 s à répondre ne répond pas.
PROBE_TIMEOUT = 1.5
#: Un 35B en Q4 a besoin de charger 20 Go depuis le disque : mesuré 20-30 s pour
#: le premier token, et davantage sur un disque froid.
START_TIMEOUT = 120.0
#: Secondes par Go de ``.gguf``. Mesuré le 12/12 : 35 Go en deux fragments sur une
#: carte de 8 Go — le plancher de 120 s expirait pendant le chargement, UH tuait le
#: serveur qu'il venait de lancer, et l'utilisateur lisait un échec alors que le
#: modèle chargeait normalement.
SECONDS_PER_GB = 10.0
#: Plafond : au-delà, on n'attend plus, on demande à l'opérateur de forcer.
START_TIMEOUT_MAX = 900.0
START_TIMEOUT_ENV = "UH_LLAMA_START_TIMEOUT"
STOP_TIMEOUT = 20.0

#: Charger un modèle Ollama dans la carte : un 7B froid sur un portable prend une
#: minute, un 32B plusieurs ; ce budget couvre le chargement, pas une génération.
WARM_TIMEOUT = 600.0
#: Ollama décharge un modèle après 5 min par défaut : un tour toutes les 10 min
#: ne repaie pas le chargement.
WARM_KEEP_ALIVE = "10m"
#: En dessous, la carte n'a pas la place d'un modèle : refuser, plutôt qu'attendre.
CARD_FLOOR_MB = 1536
POLL_INTERVAL = 0.5
GIB = 1024**3

#: En dessous, la VRAM occupée est celle du bureau : mesuré le 11/12 sur une
#: 3070 Ti 8 Go, 1353 Mo utilisés sans aucun moteur lancé. Au-dessus, c'est un
#: reste — et sans processus identifié, c'est le cache WDDM.
GHOST_MIN_MB = 2048

GHOST_SENTENCE = (
    "La carte affiche encore de la mémoire alors qu'aucun moteur local ne répond : "
    "soit Windows garde la VRAM d'un processus quitté (cache WDDM), soit un autre "
    "programme l'occupe (jeu, navigateur, montage). Ferme ces programmes ; si la "
    "mémoire reste prise, un redémarrage du PC est nécessaire."
)

#: Le seul enfant que ce module possède. Un pid enregistré couvre le cas d'un
#: autre ``uh web`` : le fichier est la mémoire partagée entre les deux.
_CHILD: Optional[Any] = None


class EngineError(RuntimeError):
    """Une action refusée ou impossible, avec sa phrase et son code HTTP."""

    def __init__(self, message: str, status: int = 409, reason: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason


# --------------------------------------------------------------------------- #
# chemins et configuration
# --------------------------------------------------------------------------- #
def _nt() -> bool:
    return os.name == "nt"


def _no_window() -> int:
    """``CREATE_NO_WINDOW`` là où il existe : l'enfant n'ouvre pas de console."""
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if _nt() else 0


def log_path() -> Path:
    """Le journal du moteur, à côté de celui d'UHB : un fichier, pas deux."""
    return uh_home() / "engine.log"


def pid_file() -> Path:
    """Où le moteur lancé par UH est enregistré, pour l'arrêter depuis un autre ``uh web``."""
    return uh_home() / "engine.pid"


def llama_url() -> str:
    return (os.environ.get(URL_ENV) or LLAMA_URL).rstrip("/")


def ollama_url() -> str:
    return (os.environ.get("UH_OLLAMA_URL") or OLLAMA_URL).rstrip("/")


def _port(url: str, fallback: int) -> int:
    try:
        return int(urlsplit(url).port or fallback)
    except ValueError:
        return fallback


def _clean_path(raw: str) -> Optional[Path]:
    value = (raw or "").strip().strip('"')
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_file() else None


def _configured_path(key: str) -> Optional[Path]:
    """Le chemin choisi dans l'interface, ou ``None``.

    Le choix vit dans ``$UH_HOME/engine.json`` et **pas** dans ``config.toml`` :
    ce dernier est édité à la main, peut contenir des tables imbriquées
    (``[mcp]``) que l'écrivain plat d'UH refuserait de préserver, et une erreur
    de configuration ne doit pas empêcher de choisir un modèle (mesuré le 12/12 :
    ConfigError « contains a nested table (mcp) » sur le poste de l'utilisateur,
    alors que le bouton venait d'être ajouté pour lui).
    """
    try:
        raw = str(_choice().get(key) or "")
    except Exception:  # noqa: BLE001 - un fichier illisible vaut « pas choisi »
        return None
    return _clean_path(raw)


def config_path() -> Path:
    """Le fichier où l'interface enregistre le binaire et le modèle."""
    return uh_home() / "engine.json"


def _choice() -> Dict[str, str]:
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: str(value) for key, value in data.items() if isinstance(value, str)}


def _save_choice(binary: Path, model: Path) -> None:
    """Écrit le choix (binaire + modèle) de façon atomique."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"binary": str(binary), "model": str(model)}, ensure_ascii=False, indent=2)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(payload + "\n", encoding="utf-8")
    os.replace(tmp, path)


def find_binary() -> Optional[Path]:
    """``UH_LLAMA_BINARY``, puis le choix de l'interface, puis le ``PATH``.

    L'environnement garde la priorité : un opérateur qui exporte une variable
    pour un test ne doit pas être contredit par un chemin enregistré la veille.
    Une variable posée mais qui ne pointe vers rien vaut « pas installé ».
    """
    override = (os.environ.get(BINARY_ENV) or "").strip()
    if override:
        return _clean_path(override)
    chosen = _configured_path("binary")
    if chosen is not None:
        return chosen
    found = shutil.which("llama-server")
    return Path(found) if found else None


def find_model() -> Optional[Path]:
    """Le ``.gguf`` à charger : ``UH_LLAMA_MODEL``, puis le choix de l'interface."""
    override = (os.environ.get(MODEL_ENV) or "").strip()
    if override:
        return _clean_path(override)
    return _configured_path("model")


# --------------------------------------------------------------------------- #
# sondes
# --------------------------------------------------------------------------- #
def _answers(url: str, path: str, timeout: float = PROBE_TIMEOUT) -> bool:
    try:
        with httpx.Client(timeout=timeout) as http:
            return http.get(f"{url}{path}").status_code == 200
    except Exception:  # noqa: BLE001 - une connexion refusée est un « non »
        return False


def llama_answers(url: Optional[str] = None) -> bool:
    """Vrai quand le serveur répond : ``/health`` (llama.cpp) ou ``/v1/models``."""
    base = (url or llama_url()).rstrip("/")
    return _answers(base, "/health") or _answers(base, "/v1/models")


def ollama_answers(url: Optional[str] = None) -> bool:
    return _answers((url or ollama_url()).rstrip("/"), "/api/tags")


# --------------------------------------------------------------------------- #
# processus
# --------------------------------------------------------------------------- #
def _kernel32() -> Any:
    """``kernel32`` sous Windows, None ailleurs.

    ``ctypes.windll`` n'est défini que sous Windows, et ``typeshed`` le sait :
    l'écrire en dur fait échouer ``mypy`` sur un runner Linux (mesuré sur la CI
    le 11/12) alors que la branche n'est jamais exécutée là-bas. On le lit donc
    sans nommer l'attribut, et ``None`` veut dire « pas de noyau Windows ici ».
    """
    windll = getattr(ctypes, "windll", None)
    return getattr(windll, "kernel32", None)


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if _nt():
        kernel32 = _kernel32()
        if kernel32 is None:  # pragma: no cover - Windows sans windll
            return False

        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return int(code.value) == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _command_line(pid: int) -> str:
    """La ligne de commande de ``pid``, ou "" quand elle ne se lit pas.

    Même sonde que ``uhb_spawn`` : un pid recyclé doit être reconnu avant tout
    ``kill``. Une sonde qui échoue renvoie "" — donc « inconnu », jamais « à tuer ».
    """
    if _nt():
        try:
            out = subprocess.run(  # noqa: S603,S607 - argv fixe, pas de shell
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            return (out.stdout or "").strip()
        except Exception:  # noqa: BLE001
            return ""
    try:
        return (
            Path(f"/proc/{int(pid)}/cmdline")
            .read_bytes()
            .decode("utf-8", "replace")
            .replace("\0", " ")
            .strip()
        )
    except OSError:
        return ""


def _pid_on_port(port: int) -> Optional[int]:
    """Le pid qui écoute sur ``port`` en loopback, d'après ``netstat``."""
    try:
        out = subprocess.run(  # noqa: S603,S607 - argv fixe, pas de shell
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except Exception:  # noqa: BLE001
        return None
    suffix = f":{port}"
    for line in (out.stdout or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[-2].upper() != "LISTENING":
            continue
        if not parts[1].endswith(suffix):
            continue
        if parts[1].split(":")[0] in ("0.0.0.0", "[::]", "::"):
            continue  # exposé au réseau : ce n'est pas le moteur local d'UH
        if parts[-1].isdigit():
            return int(parts[-1])
    return None


def record() -> Optional[Dict[str, Any]]:
    """Le moteur enregistré par un ``uh web`` (le précédent, ou celui-ci)."""
    path = pid_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        pid = int(data.get("pid") or 0)
    except (TypeError, ValueError):
        return None
    return data if pid > 0 else None


def _record_pid(pid: int, binary: str, url: str) -> None:
    try:
        path = pid_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"pid": int(pid), "binary": binary, "url": url, "at": time.time()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError:  # un $UH_HOME en lecture seule ne doit pas annuler un démarrage
        pass


def _kill(pid: int, timeout: float = STOP_TIMEOUT) -> bool:
    """Terminer ``pid`` et son arbre. Jamais d'exception, jamais de ``shell``."""
    try:
        if _nt():
            subprocess.run(  # noqa: S603,S607 - argv fixe, pas de shell
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                capture_output=True,
                timeout=timeout,
            )
        else:
            os.kill(int(pid), 15)  # SIGTERM
    except Exception:  # noqa: BLE001 - le retour est un constat, pas une promesse
        return False
    return True


def _stop_child(child: Any, timeout: float = STOP_TIMEOUT) -> None:
    """``terminate()`` puis ``kill()`` : la sortie propre d'abord."""
    poll = getattr(child, "poll", None)
    if callable(poll) and poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            child.kill()
            child.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, OSError):  # pragma: no cover - enfant increvable
            pass
    except OSError:  # pragma: no cover - déjà parti
        pass


# --------------------------------------------------------------------------- #
# VRAM
# --------------------------------------------------------------------------- #
def _run(argv: List[str], timeout: float = 5.0) -> str:
    try:
        out = subprocess.run(  # noqa: S603,S607 - argv fixe, pas de shell
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return (out.stdout or "").strip()


def vram() -> Dict[str, Any]:
    """Mémoire de la première carte, en Mo. ``measured: False`` quand elle ne se lit pas."""
    if not shutil.which("nvidia-smi"):
        return {"measured": False, "reason": "nvidia-smi absent : VRAM non mesurable"}
    text = _run(
        [
            "nvidia-smi",
            "--query-gpu=memory.total,memory.used,memory.free",
            "--format=csv,noheader,nounits",
        ]
    )
    first = text.splitlines()[0] if text else ""
    parts = [part.strip() for part in first.split(",")]
    if len(parts) < 3:
        return {"measured": False, "reason": "nvidia-smi n'a pas répondu"}
    try:
        total, used, free = (int(float(part)) for part in parts[:3])
    except ValueError:
        return {"measured": False, "reason": "réponse nvidia-smi illisible"}
    return {
        "measured": True,
        "total_mb": total,
        "used_mb": used,
        "free_mb": free,
        "total_gb": round(total / 1024, 1),
        "used_gb": round(used / 1024, 1),
        "free_gb": round(free / 1024, 1),
    }


def _ghost(memory: Dict[str, Any]) -> bool:
    """De la VRAM occupée alors qu'aucun moteur ne répond : le cache WDDM."""
    if not memory.get("measured"):
        return False
    return int(memory.get("used_mb") or 0) >= GHOST_MIN_MB


def _worth_naming(memory: Dict[str, Any]) -> bool:
    """Nommer les processus n'a de sens que si la carte est vraiment chargée.

    Mesuré le 12/12 : à 2,2 Go sur 8, la liste nommait `explorer.exe`,
    `TextInputHost.exe` et dix-huit autres clients GPU du bureau — du bruit. Le
    seuil est la moitié de la carte : au-delà, la mémoire manque pour un modèle et
    la question « qui la tient ? » a une réponse utile.
    """
    if not memory.get("measured"):
        return False
    total = int(memory.get("total_mb") or 0)
    free = int(memory.get("free_mb") or 0)
    return bool(total) and free < total / 2


def _process_name(raw: str) -> str:
    """Le nom du processus, quel que soit le séparateur rendu par le pilote.

    ``os.path.basename`` ne coupe que le séparateur de l'hôte : sur un runner
    Linux, ``F:\\…\\Cyberpunk2077.exe`` revenait entier (mesuré le 12/12, CI
    Ubuntu de la PR #149). ``nvidia-smi`` rend un chemin Windows ou POSIX selon
    la machine, donc on coupe sur les deux.
    """
    return re.split(r"[\\/]", (raw or "").strip())[-1]


def gpu_processes() -> List[Dict[str, Any]]:
    """Les processus qui utilisent une carte, d'après ``nvidia-smi``.

    Sous WDDM, le pilote rend ``[N/A]`` pour la mémoire par processus : ``used_mb``
    vaut alors ``None``. On nomme donc le processus et on n'invente aucun chiffre —
    « Cyberpunk2077.exe utilise la carte » est vrai, « il utilise 7 Go » ne serait
    pas mesuré.
    """
    text = _run(
        [
            "nvidia-smi",
            "--query-compute-apps=pid,process_name,used_memory",
            "--format=csv,noheader,nounits",
        ]
    )
    found: List[Dict[str, Any]] = []
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2 or not parts[1] or parts[1].lower() == "process_name":
            continue
        pid = int(parts[0]) if parts[0].isdigit() else 0
        used = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
        found.append({"pid": pid, "name": _process_name(parts[1]), "used_mb": used})
    return found


def _occupant_sentence(processes: List[Dict[str, Any]], memory: Dict[str, Any]) -> str:
    """Nommer ce qui tient la carte, ou "" quand on ne sait rien.

    Mesuré le 12/12 : la carte était tenue par un jeu et la phrase accusait
    « le bureau Windows », puis aurait annoncé un redémarrage. Quand le pilote
    nomme des processus, on les nomme ; quand il n'en nomme aucun, on se taît ici
    et l'appelant garde sa phrase à deux causes (autre programme, ou cache WDDM).
    """
    names = [f"{item['name']} (pid {item['pid']})" for item in processes if item.get("name")]
    if not names:
        return ""
    shown = ", ".join(names[:3])
    more = f" et {len(names) - 3} autre(s)" if len(names) > 3 else ""
    total = f" · {memory.get('used_gb')} Go utilisés au total" if memory.get("measured") else ""
    return (
        f"La carte est utilisée par {shown}{more} ; le pilote ne donne pas la VRAM "
        f"par processus sous WDDM{total}."
    )


def _sentence(
    running: bool,
    managed: bool,
    binary: Optional[Path],
    model: Optional[Path],
    memory: Dict[str, Any],
    ghost: bool,
    processes: Optional[List[Dict[str, Any]]] = None,
    *,
    ollama: bool = False,
) -> str:
    if running:
        used = f" · ~{memory.get('used_gb')} Go de VRAM utilisés" if memory.get("measured") else ""
        how = "lancé par UH" if managed else "lancé à la main"
        return f"Moteur local actif sur le port {LLAMA_PORT}{used} ({how})."
    if ollama:
        # Mesuré le 12/12 au soir : Ollama servait qwen2.5:7b et le panneau disait
        # « aucun moteur local ne répond », parce qu'il ne regardait que llama-server.
        return (
            f"Ollama répond sur {ollama_url()} : un tag Ollama se sert sans "
            "llama-server. Le bouton lance le moteur du modèle choisi."
        )
    if ghost:
        who = _occupant_sentence(processes or [], memory)
        if not who:
            return GHOST_SENTENCE
        return (
            f"{who} Ferme ce programme ; si la mémoire reste prise, un redémarrage "
            "du PC est nécessaire."
        )
    if binary is None and model is None:
        return (
            "Aucun moteur local ne répond, et aucun n'est choisi : choisis le binaire "
            "llama-server et le fichier .gguf dans cette page (ou renseigne "
            f"{BINARY_ENV} et {MODEL_ENV} dans l'environnement d'UH)."
        )
    if binary is None:
        return (
            "Aucun moteur local ne répond, et aucun binaire llama-server n'est choisi "
            f"({BINARY_ENV} ne pointe vers rien)."
        )
    if model is None:
        return (
            "Aucun moteur local ne répond, et aucun modèle .gguf n'est choisi "
            f"({MODEL_ENV} ne pointe vers rien)."
        )
    return "Aucun moteur local ne répond : UH peut démarrer le modèle configuré."


def status(url: Optional[str] = None) -> Dict[str, Any]:
    """Ce qui répond maintenant, qui l'a lancé, et ce que la carte en dit."""
    base = (url or llama_url()).rstrip("/")
    running = llama_answers(base)
    entry = record()
    pid = int(entry.get("pid") or 0) if entry else 0
    managed = bool(pid and _alive(pid))
    if running and not managed:
        pid = _pid_on_port(_port(base, LLAMA_PORT)) or pid
        managed = bool(pid and _alive(pid) and "llama-server" in _command_line(pid).lower())
    binary = find_binary()
    model = find_model()
    ollama = ollama_answers()
    memory = vram()
    ghost = bool(not running and not ollama and _ghost(memory))
    # La liste n'est demandée que quand elle explique quelque chose : un second
    # nvidia-smi à chaque poll serait un coût pour rien.
    occupied = _worth_naming(memory)
    processes = gpu_processes() if (not running and occupied) else []
    sentence = _sentence(running, managed, binary, model, memory, ghost, processes, ollama=ollama)
    # Le modèle configuré tient-il dans la carte ? Mesuré le 12/12 : Qwen4 fait
    # 32,7 Go pour 8 Go de VRAM — il tourne en débordant sur la RAM, lentement, et
    # un utilisateur qui le choisit sans le savoir croit que UH est cassé.
    size_gb = _model_size_gb(model) if model is not None else None
    total_gb = float(memory.get("total_mb") or 0) / 1024 if memory.get("measured") else 0.0
    oversized = bool(size_gb is not None and total_gb and size_gb > total_gb)
    # Le budget que `start()` appliquera : l'afficher AVANT le clic (U6/T3) évite
    # de laisser croire à une panne pendant un chargement long.
    try:
        budget_s: Optional[int] = round(start_budget(model)) if model is not None else None
    except EngineError:
        budget_s = None
    oversized_note = ""
    if size_gb is not None and oversized:
        oversized_note = (
            f"Modèle de démonstration : {round(size_gb, 1)} Go pour "
            f"{round(total_gb, 1)} Go de VRAM — il tournera en débordant sur la RAM, "
            "lentement. Pour travailler, choisis un tag Ollama de 7-8B."
        )
    if not running and not ghost and processes:
        # Une carte pleine sans « ghost » (un moteur répond, ou la mémoire est
        # ailleurs) : la phrase de base ne dit rien des 7 Go occupés.
        who = _occupant_sentence(processes, memory)
        if who:
            sentence = f"{sentence} {who}"
    # Qui tient vraiment la carte ? WDDM ne le dit pas par processus (mesuré le
    # 13/12 : `explorer.exe`, `NVIDIA Overlay.exe`… pour 7,3 Go pris), mais Ollama
    # sait exactement ce qu'il garde en VRAM. On le lui demande.
    from . import ollama_spawn

    resident = ollama_spawn.loaded() if ollama else []
    # Un modèle Ollama plus gros que la carte déborde sur la RAM : le dire avec sa
    # taille réelle (/api/ps `size`), pas seulement avec sa part de VRAM (T5).
    for item in resident:
        try:
            item["oversized"] = bool(
                total_gb and item.get("size_gb") and float(item["size_gb"]) > total_gb
            )
        except (TypeError, ValueError):
            item["oversized"] = False
    loaded_oversized = [item for item in resident if item.get("oversized")]
    oversized_loaded_note = ""
    if loaded_oversized and total_gb:
        described = ", ".join(
            f"`{item['name']}` ({float(item.get('size_gb') or 0):.1f} Go pour "
            f"{round(total_gb, 1)} Go de VRAM)"
            for item in loaded_oversized
        )
        oversized_loaded_note = (
            f"Modèle trop gros pour la carte — débordement RAM inévitable : {described}."
        )
    holder_note = ""
    if resident and not running:
        named = ", ".join(
            f"`{entry['name']}` ({entry['vram_gb']:.1f} Go)"
            if entry.get("vram_gb")
            else f"`{entry['name']}`"
            for entry in resident
        )
        holder_note = (
            f"Sur la carte : {named}, tenu(s) par Ollama. "
            "« Libérer la VRAM » le décharge sans arrêter le service."
        )
    return {
        "llama": {
            "url": base,
            "port": _port(base, LLAMA_PORT),
            "running": running,
            "managed": managed,
            "pid": pid or None,
            "configured": bool(binary and model),
            "binary": str(binary) if binary else "",
            "model": str(model) if model else "",
            "log": str(log_path()),
            "size_gb": round(float(size_gb), 1) if size_gb else None,
            "budget_s": budget_s,
            "oversized": oversized,
            "oversized_note": oversized_note,
        },
        "ollama": {"url": ollama_url(), "running": ollama, "loaded": resident},
        "holder_note": holder_note,
        "oversized_loaded_note": oversized_loaded_note,
        "vram": memory,
        "gpu_processes": processes,
        "ghost": ghost,
        "sentence": sentence,
    }


# --------------------------------------------------------------------------- #
# démarrage / arrêt / VRAM
# --------------------------------------------------------------------------- #
#: `xxx-00001-of-00002.gguf` : llama.cpp ouvre le premier fragment et charge les
#: suivants ; le budget doit compter le tout (mesuré le 12/12 : 12,5 Go comptés
#: pour un modèle de 32,8 Go, soit 125 s de budget au lieu de 328 s).
_SHARD = re.compile(r"^(?P<prefix>.+)-(?P<index>\d{5})-of-(?P<count>\d{5})\.gguf$", re.IGNORECASE)


def _model_size_gb(model: Path) -> Optional[float]:
    """Poids réel du modèle, fragments compris ; ``None`` si rien ne se lit."""
    match = _SHARD.match(model.name)
    total = 0
    if match:
        count = int(match.group("count"))
        for index in range(1, count + 1):
            shard = model.with_name(f"{match.group('prefix')}-{index:05d}-of-{count:05d}.gguf")
            try:
                total += shard.stat().st_size
            except OSError:
                continue
    if not total:
        try:
            total = model.stat().st_size
        except OSError:
            return None
    return total / GIB if total else None


def start_budget(model: Optional[Path] = None, *, size_gb: Optional[float] = None) -> float:
    """Combien de temps attendre ``/health`` : proportionnel au poids du modèle.

    ``UH_LLAMA_START_TIMEOUT`` fixe le budget à la main quand l'opérateur sait ce
    qu'il attend (un disque réseau, un modèle déjà en cache…).
    """
    override = (os.environ.get(START_TIMEOUT_ENV) or "").strip()
    if override:
        try:
            return max(1.0, float(override))
        except ValueError:
            raise EngineError(
                f"{START_TIMEOUT_ENV}={override!r} n'est pas un nombre de secondes", status=400
            ) from None
    if size_gb is None and model is not None:
        size_gb = _model_size_gb(model)
    if not size_gb:
        return START_TIMEOUT
    return min(START_TIMEOUT_MAX, max(START_TIMEOUT, SECONDS_PER_GB * size_gb))


def start(
    confirm: bool = False,
    *,
    popen: Optional[Callable[..., Any]] = None,
    probe: Optional[Callable[[], bool]] = None,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """Lancer ``llama-server`` en enfant invisible. Refusé sans clic explicite."""
    if confirm is not True:
        raise EngineError(
            "démarrer le moteur local demande un clic explicite", status=403, reason="no_consent"
        )
    base = llama_url()
    check = probe or (lambda: llama_answers(base))
    if check():
        return {"state": "already_running", **status()}

    binary = find_binary()
    model = find_model()
    if binary is None:
        raise EngineError(
            f"{BINARY_ENV} ne pointe vers aucun llama-server : rien n'a été lancé",
            status=409,
            reason="no_binary",
        )
    if model is None:
        raise EngineError(
            f"{MODEL_ENV} ne pointe vers aucun fichier .gguf : rien n'a été lancé",
            status=409,
            reason="no_model",
        )

    command = [
        str(binary),
        "-m",
        str(model),
        "--host",
        "127.0.0.1",
        "--port",
        str(_port(base, LLAMA_PORT)),
    ]
    command.extend(shlex.split(os.environ.get(ARGS_ENV) or ""))

    global _CHILD
    log = log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    spawn = popen or subprocess.Popen
    try:
        with log.open("ab") as sink:
            sink.write(f"\n[uh] starting {binary} -m {model}\n".encode("utf-8", "replace"))
            sink.flush()
            _CHILD = spawn(
                command,
                stdout=sink,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                cwd=str(model.parent),
                creationflags=_no_window(),
            )
    except OSError as exc:
        raise EngineError(
            f"llama-server n'a pas pu démarrer : {exc}", status=503, reason="spawn_failed"
        ) from exc

    child = _CHILD
    _record_pid(int(child.pid), str(binary), base)
    budget = timeout if timeout is not None else start_budget(model)
    started = time.monotonic()
    deadline = started + max(1.0, budget)
    exit_code: Optional[int] = None
    while time.monotonic() < deadline:
        if check():
            return {"state": "started", **status()}
        poll = getattr(child, "poll", None)
        if callable(poll):
            code = poll()
            if code is not None:
                exit_code = int(code)
                break
        time.sleep(POLL_INTERVAL)

    # Il n'a pas répondu : on ne laisse pas traîner ce qu'on vient de lancer.
    _stop_child(child)
    try:
        size_label = f"{model.stat().st_size / GIB:.0f} Go"
    except OSError:  # pragma: no cover - le fichier a disparu entre-temps
        size_label = "taille inconnue"
    if exit_code is not None:
        # Mesuré le 15/12 sur un GGUF fragmenté sans son premier fragment :
        # llama-server meurt en 0,24 s (« illegal split file idx: 1 »), et
        # annoncer « n'a pas répondu en 203 s » ferait accuser le budget au lieu
        # du fichier. Dire le code, la durée réelle et la dernière ligne du journal.
        elapsed = time.monotonic() - started
        excerpt = _log_tail(log)
        detail = f" — journal : {log}"
        if excerpt:
            detail = f" — dernière ligne du journal : {excerpt} — journal : {log}"
        raise EngineError(
            f"llama-server s'est arrêté en {elapsed:.1f} s avec le code {exit_code}, "
            f"avant d'être prêt{detail}",
            status=503,
            reason="start_exited",
        )
    raise EngineError(
        f"llama-server n'a pas répondu sur {base} en {int(budget)} s "
        f"(budget calculé sur {size_label} de modèle ; {START_TIMEOUT_ENV} pour forcer) "
        f"— journal : {log}",
        status=504,
        reason="start_timeout",
    )


def _log_tail(log: Path, limit: int = 2000) -> str:
    """Dernière ligne utile du journal du moteur, courte, jamais une exception.

    Sert au message d'un enfant mort trop vite (T12, mesuré le 15/12) : sans
    lui, l'utilisateur lit un échec sans la raison que llama-server a écrite.
    """
    try:
        with log.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            text = handle.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        lowered = line.lower()
        if " error " in lowered or "error" in lowered or "failed" in lowered:
            return line[:300]
    return lines[-1][:300] if lines else ""


def _looks_like_a_file(model: str) -> bool:
    text = str(model or "").strip()
    return text.lower().endswith(".gguf") or "\\" in text or "/" in text


def ollama_serves(model: str) -> Optional[bool]:
    """Ce modèle est-il servi par Ollama ? ``None`` quand rien ne permet de savoir.

    Mesuré le 12/12 au soir : ``qwen2.5:7b`` et le GGUF de Qwen4 sont deux moteurs
    différents, et le bouton « Démarrer » les confondait. La liste de tags tranche ;
    quand elle est muette (service arrêté), l'appelant retombe sur le fournisseur
    du tour plutôt que de deviner.
    """
    text = str(model or "").strip()
    if not text or _looks_like_a_file(text):
        return False
    from . import ollama_spawn

    try:
        names = ollama_spawn.models()
    except Exception:  # noqa: BLE001 - une sonde qui échoue n'est pas une réponse
        return None
    if not names:
        return None
    return text in names or any(str(name).split(":")[0] == text for name in names)


def _warm(name: str, *, client: Optional[httpx.Client] = None) -> Dict[str, Any]:
    """Charger le modèle dans la carte sans générer : ``keep_alive`` le garde prêt.

    Ollama répond à ``/api/tags`` sans qu'aucun modèle n'occupe la carte ; le
    premier tour payait alors le chargement complet et l'écran le prenait pour une
    panne. Un ``generate`` vide paie ce coût une fois, ici, et le tour suivant part
    à la vitesse du modèle.
    """
    body = {"model": name, "prompt": "", "keep_alive": WARM_KEEP_ALIVE}
    own = client is None
    http = client or httpx.Client(timeout=WARM_TIMEOUT)
    try:
        answer = http.post(f"{ollama_url()}/api/generate", json=body)
        answer.raise_for_status()
        return dict(answer.json())
    except httpx.HTTPError as exc:
        raise EngineError(
            f"Ollama n'a pas pu charger « {name} » : {exc}", status=409, reason="warm_failed"
        ) from exc
    finally:
        if own:
            http.close()


def start_for(
    model: str,
    *,
    provider: str = "",
    confirm: bool = False,
    client: Optional[httpx.Client] = None,
) -> Dict[str, Any]:
    """Démarrer le moteur qui sert *ce* modèle, pas celui que porte ``engine.json``.

    Mesuré le 12/12 au soir : ``qwen2.5:7b`` choisi dans le sélecteur, le bouton a
    lancé le GGUF de 32,7 Go configuré pour Qwen4 — la carte s'est remplie, le
    petit modèle n'a jamais eu de place, et l'écran disait seulement « le modèle
    local charge ou réfléchit ». Le bouton suit maintenant le modèle choisi :
    Ollama pour un tag, ``llama-server`` pour un .gguf.
    """
    if confirm is not True:
        raise EngineError(
            "démarrer le moteur local demande un clic explicite", status=403, reason="no_consent"
        )
    name = str(model or "").strip()
    if not name:
        raise EngineError(
            "aucun modèle choisi : le bouton ne sait pas quoi lancer",
            status=400,
            reason="no_model_choice",
        )

    local = ollama_serves(name)
    if local is None:
        # Liste muette (service arrêté) : le fournisseur du tour départage, sans
        # jamais transformer un identifiant étranger en étiquette Ollama.
        local = str(provider or "").strip().lower() == "ollama"
    if not local:
        return {"kind": "llama.cpp", "model": name, **start(confirm=True)}

    memory = vram()
    free = memory.get("free_mb")
    if memory.get("measured") and free is not None and float(free) < CARD_FLOOR_MB:
        raise EngineError(
            f"la carte est pleine ({round(float(free) / 1024, 1)} Go libres sur "
            f"{round(float(memory.get('total_mb') or 0) / 1024, 1)}) : arrêter le moteur "
            "qui la tient libère sa VRAM, puis démarrer",
            status=409,
            reason="card_full",
        )

    from . import ollama_spawn

    state = ollama_spawn.ensure()
    if state == ollama_spawn.NOT_INSTALLED:
        raise EngineError(
            "Ollama ne répond pas et ne se lance pas : vérifie qu'il est installé",
            status=409,
            reason="no_engine",
        )
    _warm(name, client=client)
    return {"kind": "ollama", "model": name, "state": state, "url": ollama_url()}


def stop(*, timeout: float = STOP_TIMEOUT) -> Dict[str, Any]:
    """Arrêter le moteur qu'UH a lancé, ou un ``llama-server`` qui tient le port."""
    global _CHILD
    stopped = False
    if _CHILD is not None:
        _stop_child(_CHILD, timeout)
        stopped = True
        _CHILD = None

    entry = record()
    if entry:
        pid = int(entry.get("pid") or 0)
        if _alive(pid):
            command = _command_line(pid)
            expected = Path(str(entry.get("binary") or "")).name.lower() or "llama-server"
            if "llama-server" not in command.lower() and expected not in command.lower():
                pid_file().unlink(missing_ok=True)
                raise EngineError(
                    "le pid enregistré appartient maintenant à un autre programme : "
                    "rien n'a été tué",
                    status=409,
                    reason="foreign_pid",
                )
            stopped = _kill(pid, timeout) or stopped
        pid_file().unlink(missing_ok=True)

    if not stopped and llama_answers():
        listening = _pid_on_port(_port(llama_url(), LLAMA_PORT))
        if listening is None or "llama-server" not in _command_line(listening).lower():
            raise EngineError(
                "le serveur qui tient le port 8000 n'est pas un llama-server identifié : "
                "UH n'arrête que ce qu'il a lancé",
                status=409,
                reason="foreign_server",
            )
        stopped = _kill(listening, timeout)

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and llama_answers():
        time.sleep(POLL_INTERVAL)
    return {"stopped": stopped, "port_open": llama_answers(), **status()}


def free_vram(confirm: bool = False, *, client: Optional[httpx.Client] = None) -> Dict[str, Any]:
    """Rendre la VRAM : Ollama par son API, llama.cpp par son processus.

    Ollama est un service Windows : ``taskkill /F`` y répond « Accès refusé » et
    laisse le modèle chargé. La seule voie propre est ``/api/generate`` avec
    ``keep_alive: 0``, qui décharge le modèle sans arrêter le service.
    """
    if confirm is not True:
        raise EngineError(
            "libérer la VRAM demande un clic explicite", status=403, reason="no_consent"
        )
    before = vram()
    unloaded: List[str] = []
    errors: List[str] = []
    own = client is None
    http = client or httpx.Client(timeout=10.0)
    try:
        loaded: List[Any] = []
        if ollama_answers():
            try:
                payload = http.get(f"{ollama_url()}/api/ps").json()
            except (httpx.HTTPError, ValueError):
                payload = {}
            if isinstance(payload, dict):
                loaded = list(payload.get("models") or [])
            for entry in loaded:
                name = str((entry or {}).get("name") or "") if isinstance(entry, dict) else ""
                if not name:
                    continue
                try:
                    answer = http.post(
                        f"{ollama_url()}/api/generate",
                        json={"model": name, "keep_alive": 0},
                    )
                except httpx.HTTPError as exc:
                    errors.append(f"{name} : {exc}")
                    continue
                if answer.status_code < 400:
                    unloaded.append(name)
                else:
                    errors.append(f"{name} : HTTP {answer.status_code}")
    finally:
        if own:
            http.close()

    if llama_answers():
        try:
            stop()
        except EngineError as exc:
            errors.append(str(exc))

    time.sleep(1.5)  # le pilote ne rend pas la mémoire dans la même milliseconde
    after = vram()
    ghost = bool(not llama_answers() and not ollama_answers() and _ghost(after))
    if ghost:
        sentence = GHOST_SENTENCE
    elif unloaded:
        sentence = (
            f"{len(unloaded)} modèle(s) déchargé(s) d'Ollama : "
            f"{after.get('free_gb', '?')} Go libres sur {after.get('total_gb', '?')} Go."
        )
    elif after.get("measured"):
        # Mesuré le 12/12 : « dont le bureau Windows » était faux, la carte était
        # tenue par un jeu. Nommer les causes possibles vaut mieux que désigner un
        # coupable qu'on n'a pas mesuré — et nommer le processus quand le pilote
        # le donne vaut mieux que les deux.
        who = _occupant_sentence(gpu_processes(), after) if _worth_naming(after) else ""
        if who:
            sentence = f"Rien à décharger. {who}"
        else:
            sentence = (
                f"Rien à décharger : {after.get('used_gb')} Go utilisés sur "
                f"{after.get('total_gb')} Go — la mémoire est tenue par un autre programme "
                "(jeu, navigateur, montage) ou par le cache WDDM de Windows."
            )
    else:
        sentence = "VRAM non mesurable sur cette machine (nvidia-smi absent)."
    return {
        "unloaded": unloaded,
        "errors": errors,
        "before": before,
        "after": after,
        "ghost": ghost,
        "sentence": sentence,
    }


# --------------------------------------------------------------------------- #
# choisir le binaire et le modèle (U6b)
# --------------------------------------------------------------------------- #
#: Une seule fenêtre de choix à la fois : deux dialogues empilés sur le bureau
#: sont impossibles à comprendre, et le second volerait le focus du premier.
_BROWSING = threading.Lock()


def _ask_path(kind: str) -> Optional[str]:
    """Le dialogue système de Windows, macOS ou Linux (Tk), ou une erreur claire.

    Un navigateur ne peut pas lire un chemin local : le dialogue s'ouvre donc
    côté serveur, sur le bureau de la machine qui fait tourner ``uh web``. C'est
    la seule façon de proposer un vrai « Parcourir » sans demander de taper
    ``C:\\...\\modele.gguf`` à la main.
    """
    try:
        import tkinter
        from tkinter import filedialog
    except Exception as exc:  # noqa: BLE001 - pas de Tk, pas d'écran, pas de dialogue
        raise EngineError(
            f"aucun dialogue système disponible ({type(exc).__name__}) : "
            "écris le chemin à la main dans le champ",
            status=409,
            reason="no_dialog",
        ) from exc
    root = tkinter.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:  # noqa: BLE001 - certains gestionnaires refusent, sans conséquence
        pass
    try:
        if kind == "binary":
            chosen = filedialog.askopenfilename(
                title="Choisir llama-server",
                filetypes=[("Exécutable", "*.exe"), ("Tous les fichiers", "*.*")],
            )
        else:
            chosen = filedialog.askopenfilename(
                title="Choisir le modèle (.gguf)",
                filetypes=[("Modèle GGUF", "*.gguf"), ("Tous les fichiers", "*.*")],
            )
    finally:
        root.destroy()
    return chosen or None


def browse(kind: str, *, picker: Optional[Callable[[str], Optional[str]]] = None) -> Dict[str, Any]:
    """Ouvre le dialogue et rend le chemin choisi, sans rien enregistrer.

    Choisir n'est pas adopter : l'écriture n'a lieu qu'au clic sur « Enregistrer »
    (:func:`choose`), qui revalide le fichier. Un annulation rend
    ``{"cancelled": true}``, pas une erreur.
    """
    if kind not in {"binary", "model"}:
        raise EngineError("on ne choisit que le binaire ou le modèle", status=400)
    if not _BROWSING.acquire(blocking=False):
        raise EngineError(
            "une fenêtre de choix est déjà ouverte sur le bureau",
            status=409,
            reason="already_open",
        )
    try:
        chosen = (picker or _ask_path)(kind)
    finally:
        _BROWSING.release()
    if not chosen:
        return {"kind": kind, "cancelled": True}
    return {"kind": kind, "cancelled": False, "path": str(chosen)}


def choose(binary: str, model: str) -> Dict[str, Any]:
    """Enregistre le binaire et le modèle choisis, après les avoir vérifiés.

    Fail-closed : un chemin qui n'existe pas, un modèle qui n'est pas un
    ``.gguf`` ou un moteur en cours d'exécution sont refusés **avant** toute
    écriture. Un mauvais chemin enregistré ressemble ensuite à une panne du
    moteur, et l'utilisateur n'a aucun moyen de le savoir.
    """
    if llama_answers():
        raise EngineError(
            "arrête le moteur avant de changer de binaire ou de modèle : "
            "le fichier en cours d'exécution ne peut pas être remplacé à chaud",
            status=409,
            reason="engine_running",
        )
    bin_path = _clean_path(binary)
    if bin_path is None:
        raise EngineError(
            f"le binaire « {(binary or '').strip()} » n'est pas un fichier existant",
            status=400,
            reason="bad_binary",
        )
    model_path = _clean_path(model)
    if model_path is None:
        raise EngineError(
            f"le modèle « {(model or '').strip()} » n'est pas un fichier existant",
            status=400,
            reason="bad_model",
        )
    if model_path.suffix.lower() != ".gguf":
        raise EngineError(
            f"« {model_path.name} » n'est pas un .gguf : llama-server ne charge que ce format",
            status=400,
            reason="not_gguf",
        )
    _save_choice(bin_path, model_path)
    return status()


def stop_if_started() -> bool:
    """Quitter UH arrête le moteur qu'UH a lancé — jamais celui du voisin."""
    entry = record()
    if not entry:
        return False
    pid = int(entry.get("pid") or 0)
    if not (_alive(pid) and "llama-server" in _command_line(pid).lower()):
        pid_file().unlink(missing_ok=True)
        return False
    return _kill(pid)


__all__ = [
    "LLAMA_PORT",
    "OLLAMA_PORT",
    "GHOST_SENTENCE",
    "EngineError",
    "BINARY_ENV",
    "MODEL_ENV",
    "browse",
    "choose",
    "free_vram",
    "find_binary",
    "find_model",
    "gpu_processes",
    "start_budget",
    "llama_answers",
    "log_path",
    "ollama_answers",
    "pid_file",
    "status",
    "start",
    "stop",
    "stop_if_started",
    "vram",
]
