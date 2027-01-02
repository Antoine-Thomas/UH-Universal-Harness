"""Compatibilité et installation de UHB dans l'environnement réellement utilisé par UH.

Ticket #196 — trois responsabilités, testables sans installation réelle :

* lire la version de UHB **dans l'interpréteur de UH** (un sous-processus court,
  jamais un import dans le processus courant) ;
* décider si le couple UH/UHB/Python est compatible, fail-closed : une version
  absente, illisible ou hors plage n'est jamais supposée compatible ;
* proposer la commande d'installation adaptée au mode d'installation de UH
  (`pipx inject` pour un venv pipx, `python -m pip install` sinon), sans jamais
  l'exécuter sans accord de l'opérateur.

La matrice publiée est `docs/COMPATIBILITY.md` : UH 1.11.x × UHB >=0.4.0,<1.0.0
× Python 3.10–3.13. Un changement de borne change ce module, le README UHB et
l'installateur UHB ensemble (test UHB dédié).
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

MIN_PYTHON = (3, 10)
MAX_TESTED_PYTHON = (3, 13)
MIN_UHB_VERSION = (0, 4, 0)
MAX_UHB_VERSION = (1, 0, 0)  # exclusif
UHB_REQUIREMENT = "uhb-harness>=0.4.0,<1.0.0"
EXPECTED = "uhb-harness >=0.4.0,<1.0.0 ; Python >=3.10 (matrice testée 3.10–3.13)"


@dataclass
class UhbStatus:
    present: bool
    version: Optional[str] = None
    source: str = "missing"  # missing | interpreter | checkout
    path: str = ""
    detail: str = ""
    compatible: bool = False
    #: GO103-B : politique d'approbation embarquée par le candidat (APPROVAL_POLICY
    #: de son uhb/core/contract.py). ``None`` = absente ou illisible → refus.
    approval_policy: Optional[int] = None


@dataclass(frozen=True)
class RuntimeVerdict:
    """Explicit runtime verdict; ``state`` avoids parsing the detail sentence."""

    compatible: bool
    state: str  # absent | compatible | incompatible
    detail: str
    source: str = ""  # absent | server | checkout | interpreter | error

    def __iter__(self):
        # Keep tuple unpacking compatible with callers expecting (compatible, detail).
        yield self.compatible
        yield self.detail


def parse_version(raw: Optional[str]) -> Optional[tuple[int, int, int]]:
    """Parse ``0.4.0`` (ou ``v0.4``) en triplet ; ``None`` si illisible."""
    if not isinstance(raw, str):
        return None
    match = re.match(r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", raw)
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    return major, minor, patch


def python_supported(version_info: Optional[Sequence[int]] = None) -> bool:
    info = version_info if version_info is not None else sys.version_info
    return (int(info[0]), int(info[1])) >= MIN_PYTHON


def version_supported(raw: Optional[str]) -> bool:
    version = parse_version(raw)
    if version is None:
        return False
    return MIN_UHB_VERSION <= version < MAX_UHB_VERSION


def parse_approval_policy_source(text: str) -> Optional[int]:
    """Lit la valeur effective de ``APPROVAL_POLICY`` dans un source Python.

    Analyse par ``ast.parse`` (GO105-B) : une expression régulière lisait la
    PREMIÈRE affectation, alors que Python applique la DERNIÈRE — un
    ``APPROVAL_POLICY = 2`` suivi de ``= 1`` passait pour compatible puis le
    serveur refusait (finding P2 de la PR #227).

    Fail-closed, sans valeur par défaut :
    * exactement UNE affectation simple au niveau module, cible unique
      ``APPROVAL_POLICY`` (les affectations multiples, même identiques, sont
      ambiguës et refusées) ;
    * valeur = constante entière littérale (``type(value) is int`` : un booléen,
      une chaîne, un flottant, un nom ou une expression sont refusés) ;
    * toute définition conditionnelle/dynamique (``if``, ``try``, boucle, ``with``,
      fonction, classe) ou annotation (``APPROVAL_POLICY: int = 2``), ou
      réassignation augmentée, rend ``None`` ;
    * source absente, invalide syntaxiquement ou sans définition → ``None``.
    """
    try:
        module = ast.parse(text or "")
    except SyntaxError:
        return None
    definitions: list[ast.expr] = []
    for node in module.body:
        if isinstance(node, ast.Assign):
            targets_policy = any(
                isinstance(t, ast.Name) and t.id == "APPROVAL_POLICY" for t in node.targets
            )
            if targets_policy:
                if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                    return None
                definitions.append(node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            if isinstance(node.target, ast.Name) and node.target.id == "APPROVAL_POLICY":
                return None
        elif isinstance(
            node,
            (
                ast.If,
                ast.Try,
                ast.For,
                ast.While,
                ast.With,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
            ),
        ):
            for sub in ast.walk(node):
                if (
                    isinstance(sub, ast.Name)
                    and sub.id == "APPROVAL_POLICY"
                    and isinstance(sub.ctx, ast.Store)
                ):
                    return None
    if len(definitions) != 1:
        return None
    value = definitions[0]
    if isinstance(value, ast.Constant) and type(value.value) is int:
        return value.value
    return None


def python_label(version_info: Optional[Sequence[int]] = None) -> str:
    info = version_info if version_info is not None else sys.version_info
    return f"{int(info[0])}.{int(info[1])}"


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


class SetupInterpreterError(RuntimeError):
    """Interpréteur cible UHB invalide ou incompatible : ``uh setup`` refuse."""


def _probe_python_version(executable: str, *, timeout: float = 10.0) -> tuple[int, int]:
    """Lit la version d'un interpréteur Python sans l'importer dans ce processus."""
    code = "import sys;print('PYTHON_VERSION=%d.%d' % sys.version_info[:2])"
    try:
        completed = subprocess.run(
            [executable, "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SetupInterpreterError(
            f"UH_UHB_PYTHON invalide : {executable!r} inaccessible ou non exécutable "
            f"({exc}) — refus fail-closed."
        ) from exc
    if completed.returncode != 0:
        detail = _last_line(completed.stderr) or _last_line(completed.stdout) or "sonde en échec"
        raise SetupInterpreterError(
            f"UH_UHB_PYTHON invalide : {executable!r} ne répond pas comme un interpréteur "
            f"Python ({detail}) — refus fail-closed."
        )
    version = ""
    for line in (completed.stdout or "").splitlines():
        if line.startswith("PYTHON_VERSION="):
            version = line.partition("=")[2].strip()
    match = re.match(r"^(\d+)\.(\d+)$", version)
    if not match:
        raise SetupInterpreterError(
            f"UH_UHB_PYTHON invalide : version Python illisible pour {executable!r} — "
            "refus fail-closed."
        )
    return int(match.group(1)), int(match.group(2))


def resolve_setup_interpreter() -> str:
    """Interpréteur cible de UHB pour ``uh setup``, indépendant du paquet installé.

    Une surcharge explicite ``UH_UHB_PYTHON`` est honorée et vérifiée (fichier
    exécutable, version >= 3.10) sans jamais exiger que ``uhb`` y soit déjà
    importable : c'est précisément l'interpréteur où il faut l'installer. Sans
    surcharge, on reprend le choix de ``uhb_spawn`` (interpréteur où UHB est
    importable), avec ``sys.executable`` en dernier recours comme auparavant.
    """
    raw = (os.environ.get("UH_UHB_PYTHON") or "").strip()
    if raw:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            if any(sep in raw for sep in ("/", "\\")):
                path = Path.cwd() / path
            else:
                found = shutil.which(raw)
                if found is None:
                    raise SetupInterpreterError(
                        f"UH_UHB_PYTHON invalide : {raw!r} introuvable dans PATH — "
                        "refus fail-closed."
                    )
                path = Path(found)
        if not path.is_file() or not os.access(path, os.X_OK):
            raise SetupInterpreterError(
                f"UH_UHB_PYTHON invalide : {str(path)!r} n'est pas un interpréteur "
                "Python exécutable — refus fail-closed."
            )
        executable = str(path)
        major, minor = _probe_python_version(executable)
        if (major, minor) < MIN_PYTHON:
            raise SetupInterpreterError(
                f"UH_UHB_PYTHON incompatible : Python {major}.{minor} dans {executable!r}, "
                f"attendu >=3.10 — refus fail-closed."
            )
        return executable

    from . import uhb_spawn

    try:
        selected = uhb_spawn.installed_interpreter()
    except Exception as exc:  # noqa: BLE001 - un doute ferme la porte
        raise SetupInterpreterError(
            f"interpréteur UHB introuvable ({type(exc).__name__}: {exc}) — refus fail-closed."
        ) from exc
    return selected or sys.executable


def probe_installed_uhb(
    python: Optional[str] = None,
    *,
    timeout: float = 10.0,
    cwd: Optional[Path] = None,
) -> UhbStatus:
    """Sonde ``import uhb`` dans l'interpréteur de UH, dans un dossier neutre.

    ``cwd`` par défaut est ``$UH_HOME/spawn`` (comme ``uhb_spawn``) : lancer la
    sonde depuis le dossier de l'opérateur verrait un voisin ``uhb/`` qui n'est
    pas le paquet installé.
    """
    executable = python or sys.executable
    if cwd is None:
        try:
            from .uhb_spawn import spawn_cwd

            cwd = spawn_cwd()
        except Exception:  # noqa: BLE001 - la sonde ne doit jamais lever
            cwd = Path.home()
    code = (
        "import uhb\n"
        "try:\n"
        "    from importlib.metadata import version as _pkg_version\n"
        "    _v = _pkg_version('uhb-harness')\n"
        "except Exception:\n"
        "    _v = str(getattr(uhb, '__version__', ''))\n"
        "print('UHB_VERSION=' + _v)\n"
        "try:\n"
        "    from uhb.core import contract as _contract\n"
        "    _policy = getattr(_contract, 'APPROVAL_POLICY', None)\n"
        "    _shown = str(_policy) if isinstance(_policy, int) and not isinstance(_policy, bool) else 'NONE'\n"
        "except Exception:\n"
        "    _shown = 'NONE'\n"
        "print('UHB_APPROVAL_POLICY=' + _shown)\n"
    )
    try:
        completed = subprocess.run(
            [executable, "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd),
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return UhbStatus(
            present=False,
            source="missing",
            path=executable,
            detail=f"sonde UHB impossible : {exc}",
        )
    if completed.returncode != 0:
        detail = _last_line(completed.stderr) or _last_line(completed.stdout)
        return UhbStatus(
            present=False,
            source="missing",
            path=executable,
            detail=detail or "uhb n'est pas importable dans l'interpréteur de UH",
        )
    version = ""
    policy_raw = ""
    for line in (completed.stdout or "").splitlines():
        if line.startswith("UHB_VERSION="):
            version = line.partition("=")[2].strip()
        elif line.startswith("UHB_APPROVAL_POLICY="):
            policy_raw = line.partition("=")[2].strip()
    status = UhbStatus(
        present=True,
        version=version or None,
        source="interpreter",
        path=executable,
        detail="paquet uhb importable dans l'environnement de UH",
        approval_policy=int(policy_raw) if policy_raw.isdigit() else None,
    )
    status.compatible = version_supported(status.version)
    return status


def probe_checkout_uhb(checkout: Optional[Path] = None) -> UhbStatus:
    """Lit la version d'un checkout UHB sans l'importer."""
    path = checkout
    if path is None:
        try:
            from .uhb_spawn import find_checkout

            path = find_checkout()
        except Exception:  # noqa: BLE001
            path = None
    if path is None:
        return UhbStatus(present=False, source="missing", detail="aucun checkout UHB")
    init = Path(path) / "uhb" / "__init__.py"
    try:
        text = init.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return UhbStatus(
            present=False,
            source="missing",
            path=str(path),
            detail="checkout UHB sans uhb/__init__.py",
        )
    match = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
    contract_file = Path(path) / "uhb" / "core" / "contract.py"
    try:
        contract_text = contract_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        contract_text = ""
    status = UhbStatus(
        present=True,
        version=match.group(1) if match else None,
        source="checkout",
        path=str(path),
        detail="checkout UHB détecté (pas forcément importable par l'interpréteur de UH)",
        approval_policy=parse_approval_policy_source(contract_text),
    )
    status.compatible = version_supported(status.version)
    return status


def detect_uhb(python: Optional[str] = None) -> UhbStatus:
    """Version importable dans UH d'abord ; sinon le checkout éventuel."""
    installed = probe_installed_uhb(python)
    if installed.present:
        return installed
    checkout = probe_checkout_uhb()
    if checkout.present:
        return checkout
    return installed


def assess(
    status: UhbStatus, *, python_version: Optional[Sequence[int]] = None
) -> tuple[bool, str]:
    """Compatibilité fail-closed ; le message nomme détecté et attendu."""
    if not python_supported(python_version):
        found = python_label(python_version)
        return (
            False,
            f"Python {found} incompatible : UH et UHB exigent Python >=3.10 "
            f"(matrice testée 3.10–3.13).",
        )
    if not status.present:
        return (
            False,
            "UHB absent de l'environnement de UH : aucune version détectée ; "
            f"attendu {EXPECTED}. Lancer `uh setup --full` pour l'installer.",
        )
    if not status.version:
        return (
            False,
            f"UHB détecté ({status.source}) mais version illisible : attendu {EXPECTED}. "
            "UH refuse de supposer ce qu'il ne peut pas lire.",
        )
    if not version_supported(status.version):
        return (
            False,
            f"UHB {status.version} incompatible (détecté dans {status.source}) : "
            f"attendu {EXPECTED}. UH refuse tout appel à UHB ; "
            "mettez UH et UHB à jour ensemble.",
        )
    from . import contract as uh_contract

    if status.approval_policy is None or status.approval_policy < uh_contract.APPROVAL_POLICY:
        return (
            False,
            f"UHB {status.version} ({status.source}) publie la politique d'approbation "
            f"{status.approval_policy!r} mais UH exige {uh_contract.APPROVAL_POLICY} : "
            "refus fail-closed, aucun outil ne sera exécuté ; mettez UH et UHB à jour ensemble.",
        )
    return (
        True,
        f"UHB {status.version} compatible (source {status.source}) ; "
        f"Python {python_label(python_version)} ; attendu {EXPECTED}.",
    )


def pipx_prefixes(prefix: Optional[str] = None) -> list[Path]:
    """Chemins qui trahissent un UH installé par pipx (sans appeler pipx)."""
    found: list[Path] = []
    home = (os.environ.get("PIPX_HOME") or "").strip()
    if home:
        found.append(Path(home).expanduser())
    found.append(Path(prefix or sys.prefix).expanduser())
    return found


def is_pipx_environment(prefix: Optional[str] = None) -> bool:
    """Vrai si le préfixe de UH est celui d'un venv pipx (``.../pipx/venvs/...``)."""
    env_home = (os.environ.get("PIPX_HOME") or "").strip()
    raw_prefix = Path(prefix or sys.prefix).expanduser()
    try:
        resolved = raw_prefix.resolve()
    except OSError:
        resolved = raw_prefix
    if env_home:
        try:
            base = Path(env_home).expanduser().resolve()
            if resolved == base or base in resolved.parents:
                return True
        except OSError:
            pass
    parts = {part.lower() for part in resolved.parts}
    return "pipx" in parts and "venvs" in parts


#: Durée courte documentée du verdict de compatibilité runtime : un serveur qui
#: redémarre ou une mise à jour hors `uh setup --full` est revu au plus tard après
#: ce délai ; `uh setup --full` invalide immédiatement le cache.
RUNTIME_CACHE_TTL = 5.0
_RUNTIME_CACHE: dict[tuple, tuple[float, RuntimeVerdict]] = {}
_UNSET = object()


def invalidate_runtime_cache() -> None:
    """Oublie les verdicts mémorisés après une installation ou mise à jour."""
    _RUNTIME_CACHE.clear()


def _uhb_url() -> Optional[str]:
    """URL UHB loopback configurée (``None`` si désactivée ou non loopback)."""
    from . import uhb_spawn

    return uhb_spawn.url()


def _port_open(url_value: str) -> bool:
    from . import uhb_spawn

    return uhb_spawn.port_open(url_value, timeout=0.3)


def _http_get_status(url_value: str):
    """Seule requête autorisée avant le verdict : GET /status en lecture seule."""
    import httpx

    return httpx.get(f"{url_value}/status", timeout=1.0)


def _server_verdict(target: str) -> RuntimeVerdict:
    """Juge la version du serveur déjà lancé via son ``GET /status``."""
    try:
        response = _http_get_status(target)
    except Exception as exc:  # noqa: BLE001 - un /status muet ferme la porte
        cause = type(exc).__name__
        if "Timeout" in cause:
            cause = f"{cause}, trop lent"
        return RuntimeVerdict(
            False,
            "incompatible",
            f"serveur UHB déjà présent sur {target} mais GET /status muet "
            f"({cause}) : version inconnue, refus fail-closed.",
            "server",
        )
    status_code = getattr(response, "status_code", 0)
    if status_code != 200:
        return RuntimeVerdict(
            False,
            "incompatible",
            f"serveur UHB déjà présent sur {target} mais GET /status a répondu "
            f"HTTP {status_code} : version inconnue, refus fail-closed.",
            "server",
        )
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001
        return RuntimeVerdict(
            False,
            "incompatible",
            f"serveur UHB déjà présent sur {target} mais GET /status illisible "
            "(JSON invalide) : version inconnue, refus fail-closed.",
            "server",
        )
    raw_version = payload.get("version") if isinstance(payload, dict) else None
    if not isinstance(raw_version, str) or parse_version(raw_version) is None:
        return RuntimeVerdict(
            False,
            "incompatible",
            f"serveur UHB déjà présent sur {target} mais GET /status sans version "
            f"lisible ({raw_version!r}) : refus fail-closed.",
            "server",
        )
    status = UhbStatus(
        present=True,
        version=raw_version.strip(),
        source=f"serveur UHB ({target})",
        path=target,
    )
    from . import contract as uh_contract

    status.approval_policy = uh_contract.approval_policy(
        payload if isinstance(payload, dict) else {}
    )
    status.compatible = version_supported(status.version)
    compatible, detail = assess(status)
    if not compatible:
        return RuntimeVerdict(False, "incompatible", detail, "server")
    return RuntimeVerdict(True, "compatible", detail, "server")


def _local_launch_verdict(
    python: Optional[str],
    checkout: Optional[Path],
    derive_checkout: bool,
) -> RuntimeVerdict:
    """Juge ce que ``uhb_spawn.ensure`` lancerait s'il n'y a aucun serveur.

    Un checkout présent prime sur le paquet installé dans le venv de UH : c'est
    le checkout que le lancement utilise. Sans checkout, seul l'interpréteur que
    ``uhb_spawn`` choisirait est sondé.
    """
    from . import uhb_spawn

    if derive_checkout:
        checkout = uhb_spawn.find_checkout()
    if checkout is not None:
        status = probe_checkout_uhb(checkout)
        if not status.present:
            return RuntimeVerdict(
                False,
                "incompatible",
                f"checkout UHB {checkout} : version illisible "
                f"({status.detail or 'uhb/__init__.py absent'}) — refus fail-closed.",
                "checkout",
            )
        compatible, detail = assess(status)
        return RuntimeVerdict(
            compatible, "compatible" if compatible else "incompatible", detail, "checkout"
        )
    if python is None:
        python = uhb_spawn.installed_interpreter()
    if python is None:
        return RuntimeVerdict(
            True,
            "absent",
            "UHB absent : aucun serveur, aucun checkout, aucun paquet importable ; "
            "UH reste utilisable sans UHB.",
            "absent",
        )
    status = probe_installed_uhb(python)
    if not status.present:
        return RuntimeVerdict(
            False,
            "incompatible",
            f"UHB introuvable ou illisible dans l'interpréteur choisi ({python}) : "
            f"{status.detail or 'sonde en échec'} — refus fail-closed.",
            "interpreter",
        )
    compatible, detail = assess(status)
    return RuntimeVerdict(
        compatible, "compatible" if compatible else "incompatible", detail, "interpreter"
    )


def setup_verdict(
    *,
    python: Optional[str] = None,
    probe_server: bool = True,
) -> RuntimeVerdict:
    """Ordered setup view: running server, then checkout, then package.

    Same precedence as ``runtime_verdict``; ``uh setup`` uses the explicit
    ``source`` to know whether installing a package can repair the mismatch.
    """
    try:
        target = _uhb_url() if probe_server else None
        if target and _port_open(target):
            verdict = _server_verdict(target)
            return RuntimeVerdict(verdict.compatible, verdict.state, verdict.detail, "server")
        checkout = probe_checkout_uhb()
        if checkout.present:
            compatible, detail = assess(checkout)
            return RuntimeVerdict(
                compatible, "compatible" if compatible else "incompatible", detail, "checkout"
            )
        installed = probe_installed_uhb(python)
        if installed.present:
            compatible, detail = assess(installed)
            return RuntimeVerdict(
                compatible, "compatible" if compatible else "incompatible", detail, "interpreter"
            )
        return RuntimeVerdict(
            True,
            "absent",
            "UHB absent de l'environnement de UH : aucune version détectée.",
            "absent",
        )
    except Exception as exc:  # noqa: BLE001 - un doute ferme la porte
        return RuntimeVerdict(
            False,
            "incompatible",
            f"verdict de compatibilité UHB impossible ({type(exc).__name__}: {exc}) "
            "— refus fail-closed.",
            "error",
        )


def runtime_verdict(
    python: Optional[str] = None,
    *,
    checkout: object = _UNSET,
    probe_server: bool = True,
) -> RuntimeVerdict:
    """Verdict sur le UHB réellement utilisé, avec cache court (5 s).

    Ordre : un serveur qui répond déjà sur l'URL UHB loopback est jugé sur son
    ``GET /status`` ; sinon on juge le checkout que le lancement utiliserait, et
    seulement à défaut le paquet installé dans l'interpréteur choisi. Une
    version illisible, un ``/status`` muet ou une erreur de sonde ferment la
    porte (fail-closed) avec la cause dans le message.
    """
    from . import uhb_spawn

    derive_checkout = checkout is _UNSET
    checkout_value: Optional[Path] = None if derive_checkout else checkout  # type: ignore[assignment]
    key = (
        python or "",
        str(checkout_value) if checkout_value is not None else "",
        derive_checkout,
        probe_server,
        os.environ.get("UH_UHB_URL", ""),
        os.environ.get("UH_UHB_PATH", ""),
        id(_uhb_url),
        id(_port_open),
        id(_http_get_status),
        id(probe_installed_uhb),
        id(probe_checkout_uhb),
        id(assess),
        id(uhb_spawn.url),
        id(uhb_spawn.port_open),
        id(uhb_spawn.find_checkout),
        id(uhb_spawn.installed_interpreter),
    )
    now = time.monotonic()
    cached = _RUNTIME_CACHE.get(key)
    if cached is not None and now - cached[0] < RUNTIME_CACHE_TTL:
        return cached[1]
    try:
        target = _uhb_url() if probe_server else None
        if target and _port_open(target):
            verdict = _server_verdict(target)
        else:
            verdict = _local_launch_verdict(python, checkout_value, derive_checkout)
    except Exception as exc:  # noqa: BLE001 - un doute sur la version ferme la porte
        verdict = RuntimeVerdict(
            False,
            "incompatible",
            f"verdict de compatibilité UHB impossible ({type(exc).__name__}: {exc}) "
            "— refus fail-closed.",
            "error",
        )
    _RUNTIME_CACHE[key] = (now, verdict)
    return verdict


def runtime_refusal(
    python: Optional[str] = None,
    *,
    checkout: object = _UNSET,
    probe_server: bool = True,
) -> str:
    """Raison du refus d'appeler/lancer UHB, ou ``""`` si compatible ou absent."""
    verdict = runtime_verdict(python, checkout=checkout, probe_server=probe_server)
    return "" if verdict.compatible else verdict.detail


def _same_interpreter(left: Optional[str], right: Optional[str]) -> bool:
    """Compare two interpreter paths without resolving venv symlinks.

    A symlink in each venv may point to the same base Python while selecting a
    different environment through ``sys.prefix``; resolving it would wrongly
    make two distinct environments look identical.
    """
    if not left or not right:
        return False
    try:
        return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))
    except (OSError, ValueError):
        return left == right


def install_command(
    *,
    prefix: Optional[str] = None,
    python: Optional[str] = None,
    pipx: Optional[str] = None,
    upgrade: bool = False,
) -> list[str]:
    """La commande exacte à montrer puis exécuter après accord.

    ``upgrade=True`` force la mise à jour d'un UHB déjà installé : ``pip
    install -U`` ou ``pipx inject --force`` selon le mode d'installation de UH.
    ``pipx inject`` targets UH's pipx-managed ``uh-harness`` environment only:
    when ``python`` selects a different interpreter (``UH_UHB_PYTHON``), the
    package must be installed into that interpreter instead.
    """
    if is_pipx_environment(prefix) and (
        python is None or _same_interpreter(python, sys.executable)
    ):
        command = [pipx or shutil.which("pipx") or "pipx", "inject"]
        if upgrade:
            command.append("--force")
        command.extend(["uh-harness", UHB_REQUIREMENT])
        return command
    command = [python or sys.executable, "-m", "pip", "install"]
    if upgrade:
        command.append("-U")
    command.append(UHB_REQUIREMENT)
    return command


def run_command(command: Sequence[str], *, timeout: float = 600.0) -> tuple[int, str, str]:
    """Exécute la commande consentie ; aucune exception ne remonte au CLI."""
    try:
        completed = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"
    return completed.returncode, completed.stdout or "", completed.stderr or ""
