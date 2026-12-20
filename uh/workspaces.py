"""Dossiers autorisés dossier par dossier, et verrou du workspace actif (lot 3).

L'état vit dans ``$UH_HOME/allowed_workspaces.json``, un fichier que UH gère seul :
``config.toml`` (et le bloc ``[providers.file]`` ou la définition du serveur MCP
``atelier``) n'est jamais réécrit. ``sandbox.configured_paths()`` relit ce registre à
chaque construction de toolset, donc un dossier autorisé ici compte au tour suivant,
sans redémarrage.

Deux règles, toutes deux fail-closed :

* **Un chemin n'entre qu'après résolution réelle** (``resolve(strict=True)``) et le
  refus des dossiers protégés - système, ``$UH_HOME``, dossier personnel, ``~/.ssh``,
  racine de disque, et les dossiers personnels entiers (Bureau, Documents,
  Téléchargements, ``~/uh-workspace``) que seuls leurs sous-dossiers peuvent ouvrir.
* **La lecture réapplique la même politique** : un fichier modifié à la main qui
  nommerait ``~/Desktop`` ou ``/etc`` est ignoré, pas obéi.
* Le verrou (``locked_path``) fige le workspace actif : ``/api/projects/switch`` et
  ``ChatSession.set_workspace`` le consultent avant de bouger quoi que ce soit. Il ne
  survit pas à la suppression du fichier, et un verrou posé sur un dossier disparu
  reste un verrou.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

ALLOWED_FILE = "allowed_workspaces.json"
#: Dossiers personnels entiers que le registre ne peut pas ouvrir : leurs sous-dossiers
#: seulement. `uh-workspace` y figure parce que le sandbox l'autorise déjà par défaut.
PERSONAL_ROOTS = ("Desktop", "Documents", "Downloads", "uh-workspace")
#: Dossiers de secrets sous le dossier personnel : refusés, eux et tous leurs enfants,
#: comme destinations d'écriture (clés cloud, gpg, ssh, config d'outils, identités
#: Azure/Kubernetes/Docker). Mesuré par l'audit #170 : ~/.aws, ~/.gnupg, ~/.config
#: étaient acceptés comme dossiers autorisés.
SECRET_DIRECTORIES = (
    ".aws",
    ".gnupg",
    ".config",
    ".ssh",
    "AppData",
    ".azure",
    ".kube",
    ".docker",
)


class WorkspacesError(RuntimeError):
    """Un refus lisible par l'interface : rien n'a été écrit.

    ``status`` est le code HTTP que la route doit rendre : 400 pour un chemin
    invalide, 403 pour un dossier protégé.
    """

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _home_dir() -> Path:
    """Le dossier personnel résolu. Une couture : les tests le pointent ailleurs."""
    return Path.home().resolve()


def home() -> Path:
    return Path(os.environ.get("UH_HOME") or (Path.home() / ".uh"))


def allowed_file() -> Path:
    return home() / ALLOWED_FILE


def _default() -> dict[str, Any]:
    return {"version": 1, "allowed": [], "locked_path": None}


def load() -> dict[str, Any]:
    """Le registre, tolérant : absent ou cassé vaut un registre vide, jamais une panne."""
    target = allowed_file()
    if not target.is_file():
        return _default()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _default()
    if not isinstance(data, dict):
        return _default()
    rows: list[dict[str, Any]] = []
    for row in data.get("allowed") or []:
        if not isinstance(row, dict):
            continue
        path = row.get("path")
        if not isinstance(path, str) or not path.strip():
            continue
        clean = path.strip()
        rows.append(
            {
                "path": clean,
                "label": str(row.get("label") or Path(clean).name or clean)[:80],
                "added": str(row.get("added") or ""),
            }
        )
    locked = data.get("locked_path")
    return {
        "version": 1,
        "allowed": rows,
        "locked_path": locked.strip() if isinstance(locked, str) and locked.strip() else None,
    }


def save(data: dict[str, Any]) -> None:
    """Écriture atomique (tmp + replace), comme ``projects.save_registry``."""
    target = allowed_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "allowed": list(data.get("allowed") or []),
        "locked_path": data.get("locked_path") or None,
    }
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)


def _in_os_temp(path: Path) -> bool:
    """Vrai quand ``path`` RÉSOLU vit sous le dossier temporaire réel de l'OS.

    Sous Windows, ``tempfile.gettempdir()`` est ``C:\\Users\\<user>\\AppData\\Local\\Temp`` :
    refuser tout AppData couperait pytest (tmp_path) et les workspaces temporaires
    légitimes. Seul le sous-arbre du dossier temporaire résolu est exempté pour le
    nom ``AppData`` : un dossier nommé ``Temp`` ailleurs, ou un lien/jonction qui
    en sort, est résolu puis refusé. Le reste de AppData (Roaming, Local hors Temp)
    reste refusé.
    """
    try:
        import tempfile

        resolved = Path(path).expanduser().resolve()
        root = Path(tempfile.gettempdir()).expanduser().resolve()
    except OSError:  # pragma: no cover - exotic paths only
        return False
    return resolved == root or root in resolved.parents


def secret_reason(resolved: Path) -> str:
    """Pourquoi ``resolved`` est un dossier de secrets (ou dedans), ou ``""``.

    Partagée avec ``sandbox.is_allowed`` : le refus est prioritaire sur toute
    autorisation (workspace, ``UH_ALLOWED_PATHS``, registre).
    """
    home_dir = _home_dir()
    for name in SECRET_DIRECTORIES:
        if name == "AppData" and _in_os_temp(resolved):
            continue
        secret = home_dir / name
        if resolved == secret or secret in resolved.parents:
            return f"{resolved} est un dossier de secrets ({name}) : UH ne l'autorise jamais"
    return ""


def protected_reason(resolved: Path) -> str:
    """Pourquoi ``resolved`` ne peut jamais être un dossier autorisé, ou ``""``.

    Partagée avec ``projects._init_forbidden_reason`` : une seule copie de la politique.
    """
    from . import sandbox

    if sandbox.is_system_directory(resolved) or sandbox.is_uh_home(resolved):
        return f"{resolved} est un dossier protégé : UH ne l'autorise jamais"
    home_dir = _home_dir()
    if resolved == home_dir:
        return "le dossier personnel entier ne peut pas être autorisé : choisis un sous-dossier"
    if resolved in home_dir.parents:
        return f"{resolved} est un ancêtre du dossier personnel : UH ne l'autorise jamais"
    try:
        uh_home = home().expanduser().resolve()
    except OSError:  # pragma: no cover - exotic paths only
        uh_home = home().expanduser()
    if resolved in uh_home.parents:
        return f"{resolved} est un ancêtre de $UH_HOME : UH ne l'autorise jamais"
    secret = secret_reason(resolved)
    if secret:
        return secret
    if resolved.parent == resolved:
        return f"{resolved} est une racine de disque"
    for name in PERSONAL_ROOTS:
        if resolved == home_dir / name:
            return f"{resolved} est un dossier personnel entier : choisis un sous-dossier"
    return ""


def _under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _same(left: str, right: str) -> bool:
    return os.path.normcase(left) == os.path.normcase(right)


def allowed_roots() -> list[Path]:
    """Les racines du registre que ``sandbox.configured_paths()`` accepte de lire.

    La politique d'écriture est rejouée ici : un fichier édité à la main ne peut ni
    ouvrir ``~/Desktop`` ni pointer ``$UH_HOME`` ni un dossier système, et une entrée
    disparue du disque est ignorée au lieu de faire échouer les toolsets.
    """
    roots: list[Path] = []
    for row in load()["allowed"]:
        try:
            resolved = Path(str(row["path"])).expanduser().resolve(strict=True)
        except OSError:
            continue
        if not resolved.is_dir() or protected_reason(resolved):
            continue
        if not any(_same(str(resolved), str(seen)) for seen in roots):
            roots.append(resolved)
    return roots


def allow(raw: str | Path) -> dict[str, Any]:
    """Ajoute un sous-dossier précis au registre, après validation réelle du chemin."""
    text = str(raw or "").strip()
    if not text:
        raise WorkspacesError("chemin requis")
    try:
        resolved = Path(text).expanduser().resolve(strict=True)
    except OSError as exc:
        raise WorkspacesError(f"dossier introuvable : {text}") from exc
    if not resolved.is_dir():
        raise WorkspacesError(f"pas un dossier : {resolved}")
    reason = protected_reason(resolved)
    if reason:
        raise WorkspacesError(reason, status=403)
    data = load()
    for row in data["allowed"]:
        try:
            existing = Path(str(row["path"])).expanduser().resolve(strict=True)
        except OSError:
            existing = Path(str(row["path"])).expanduser()
        if _under(resolved, existing):
            return {
                "ok": True,
                "path": str(resolved),
                "added": False,
                "covered_by": str(existing),
                "workspaces": data["allowed"],
            }
    entry = {
        "path": str(resolved),
        "label": (resolved.name or str(resolved))[:80],
        "added": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    rows = [entry, *data["allowed"]][:200]
    data["allowed"] = rows
    save(data)
    return {"ok": True, "path": str(resolved), "added": True, "workspaces": rows}


def forget(raw: str | Path) -> dict[str, Any]:
    """Retire une entrée par son chemin enregistré (sans exiger qu'il existe encore)."""
    text = str(raw or "").strip()
    if not text:
        raise WorkspacesError("chemin requis")
    target = str(Path(text).expanduser())
    data = load()
    kept = [row for row in data["allowed"] if not _same(str(row["path"]), target)]
    removed = len(kept) != len(data["allowed"])
    if removed:
        data["allowed"] = kept
        save(data)
    return {"ok": True, "removed": removed, "workspaces": data["allowed"]}


def lock_state() -> dict[str, Any]:
    locked = load()["locked_path"]
    return {"locked": bool(locked), "path": locked}


def locked_path() -> str | None:
    """Le workspace verrouillé, ou ``None``. Lu sur le disque à chaque appel."""
    value = load()["locked_path"]
    return value if isinstance(value, str) and value else None


def set_lock(locked: bool, active: Path) -> dict[str, Any]:
    """Pose ou lève le verrou. Aucun verrou n'exige que le dossier soit dans la liste."""
    data = load()
    data["locked_path"] = str(active) if locked else None
    save(data)
    return {"locked": bool(locked), "path": data["locked_path"]}


__all__ = [
    "ALLOWED_FILE",
    "PERSONAL_ROOTS",
    "SECRET_DIRECTORIES",
    "WorkspacesError",
    "allow",
    "allowed_file",
    "allowed_roots",
    "forget",
    "home",
    "load",
    "lock_state",
    "locked_path",
    "protected_reason",
    "save",
    "secret_reason",
    "set_lock",
]
