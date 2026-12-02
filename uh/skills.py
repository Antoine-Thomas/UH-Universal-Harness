"""Skills: markdown files the operator owns, in a folder they can open.

A skill is one ``.md`` file - a title, a one-line description, and instructions
written in plain prose. No database, no index, no export step: if you can read it
in VS Code or Obsidian you own it, and the archive in :mod:`uh.backup` carries it
for free.

Two roots, scanned in this order:

* ``$UH_HOME/skills`` - yours. Creating one writes a file there, never anywhere
  else;
* ``uh/skills`` inside the package - the ones shipped with UH. They are read-only
  from here: a native skill that the user can edit is a native skill that the next
  upgrade overwrites.

The parser is deliberately forgiving (a skill written by hand in a text editor
must not need a schema) and the writer is deliberately strict (a name that could
escape the folder is refused, not sanitised).
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .config import uh_home

#: A filename the API will accept: lowercase, digits, dash, underscore.
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
#: Longest acceptable title/description, so a paste cannot fill the folder.
MAX_TITLE = 120
MAX_DESCRIPTION = 240
MAX_INSTRUCTIONS = 20_000
#: Longest file read at all: a Skill is prose, and a truncated 500 MB read is a
#: way to freeze the panel. Checked on ``stat()`` before any decoding happens.
MAX_SKILL_BYTES = 1 << 20
#: Shipped skills, next to this module.
NATIVE_ROOT = Path(__file__).resolve().parent / "skills_native"

TEMPLATE = """# {title}

> {description}

## Instructions

{instructions}
"""


class SkillError(ValueError):
    """The skill cannot be read or written; the message says why."""


def user_dir(home: Optional[Path] = None) -> Path:
    return (home or uh_home()) / "skills"


def native_dir() -> Path:
    return NATIVE_ROOT


def _slug(value: str) -> str:
    """A title into a filename: accents folded, spaces dashed, nothing exotic."""
    text = (value or "").strip().lower()
    for source, target in (
        ("àâäá", "a"),
        ("éèêë", "e"),
        ("îïí", "i"),
        ("ôöó", "o"),
        ("ùûüú", "u"),
        ("ç", "c"),
        ("ñ", "n"),
    ):
        for char in source:
            text = text.replace(char, target)
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:64]


def parse(text: str, fallback_name: str = "") -> Dict[str, str]:
    """Title, description and instructions out of a markdown file.

    The conventions are loose on purpose: ``# Title``, an optional ``> line``
    description, an optional ``## Instructions`` heading. Anything else is
    instructions - a hand-written file is a valid skill.
    """
    text = strip_capabilities(text or "")
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title = ""
    description = ""
    instructions: List[str] = []
    in_instructions = False
    started = False
    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not in_instructions and not title and stripped.startswith("# "):
            title = stripped[2:].strip()
            continue
        if not in_instructions and stripped.startswith("## "):
            # Only an "instructions" heading starts the body; any other heading is
            # part of it, so a hand-written file keeps its structure.
            if "instruction" in stripped.lower():
                in_instructions = True
                started = True
            else:
                instructions.append(line)
                started = True
            continue
        if not in_instructions and not started and not description and stripped.startswith(">"):
            description = stripped[1:].strip()
            continue
        instructions.append(line)
        if stripped:
            started = True
    body = "\n".join(instructions).strip()
    return {
        "title": title or fallback_name or "Untitled skill",
        "description": description[:MAX_DESCRIPTION],
        "instructions": body[:MAX_INSTRUCTIONS],
    }


def _entry(path: Path, origin: str) -> Optional[Dict[str, Any]]:
    """One listing row, or ``None`` when the file cannot even be stat'ed.

    A Skill is a file the operator can edit with anything, including an editor
    that writes latin-1 or a sync client that leaves a half-written file: one
    bad byte must never empty the panel. ``UnicodeDecodeError`` is a
    ``ValueError``, not an ``OSError`` - it used to escape this function and take
    ``/api/skills`` down (measured 01/12). The row stays, marked ``unreadable``
    with the reason, so the interface can say which file to fix.
    """
    try:
        stat = path.stat()
    except OSError:
        return None
    common: Dict[str, Any] = {
        "name": path.stem,
        "title": path.stem,
        "description": "",
        "capabilities": [],
        "instructions_chars": 0,
        "origin": origin,
        "native": origin == "native",
        "path": str(path),
        "bytes": stat.st_size,
        "modified": datetime.fromtimestamp(stat.st_mtime)
        .astimezone()
        .isoformat(timespec="seconds"),
    }
    if stat.st_size > MAX_SKILL_BYTES:
        return {**common, "unreadable": f"trop volumineux ({stat.st_size} octets)"}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {**common, "unreadable": "UTF-8 invalide"}
    except OSError:
        return None
    text = text.lstrip("\ufeff")
    parsed = parse(text, fallback_name=path.stem)
    return {
        **common,
        "title": parsed["title"],
        "description": parsed["description"],
        "capabilities": parse_capabilities(text),
        "instructions_chars": len(parsed["instructions"]),
        "unreadable": "",
    }


def list_skills(home: Optional[Path] = None) -> Dict[str, Any]:
    """Both roots, user first. A missing folder is an empty list, not an error."""
    found: List[Dict[str, Any]] = []
    for origin, folder in (("user", user_dir(home)), ("native", native_dir())):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            entry = _entry(path, origin)
            if entry is not None:
                found.append(entry)
    return {
        "skills": found,
        "user": sum(1 for entry in found if entry["origin"] == "user"),
        "native": sum(1 for entry in found if entry["origin"] == "native"),
        "user_dir": str(user_dir(home)),
        "native_dir": str(native_dir()),
        "native_available": native_dir().is_dir() and any(native_dir().glob("*.md")),
    }


def read_skill(name: str, home: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """One skill's full text, user root first, then native."""
    stem = (name or "").strip()
    if not NAME.match(stem):
        return None
    for origin, folder in (("user", user_dir(home)), ("native", native_dir())):
        path = folder / f"{stem}.md"
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            return None
        if stat.st_size > MAX_SKILL_BYTES:
            raise SkillError(f"{stem}.md est trop volumineux ({stat.st_size} octets)")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise SkillError(f"{stem}.md n'est pas de l'UTF-8 valide") from exc
        except OSError:
            return None
        text = text.lstrip("\ufeff")
        parsed = parse(text, fallback_name=stem)
        return {
            "name": stem,
            "origin": origin,
            "native": origin == "native",
            "path": str(path),
            "text": text,
            **parsed,
        }
    return None


def create(
    *,
    title: str,
    description: str,
    instructions: str,
    name: Optional[str] = None,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Write one new skill file. Refuses anything that stays outside the folder."""
    clean_title = (title or "").strip()[:MAX_TITLE]
    clean_description = (description or "").strip()[:MAX_DESCRIPTION]
    clean_instructions = (instructions or "").strip()[:MAX_INSTRUCTIONS]
    if not clean_title:
        raise SkillError("a skill needs a title")
    if not clean_instructions:
        raise SkillError("a skill needs instructions: a title alone teaches nothing")
    stem = (name or _slug(clean_title)).strip().lower()
    if not NAME.match(stem):
        raise SkillError("the name becomes a file name: lowercase letters, digits, - and _ only")
    folder = user_dir(home)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stem}.md"
    if path.exists():
        raise SkillError(f"{stem}.md already exists: pick another name")
    text = TEMPLATE.format(
        title=clean_title, description=clean_description, instructions=clean_instructions
    )
    try:
        path.write_bytes(text.replace(chr(13) + chr(10), chr(10)).encode("utf-8"))
    except OSError as exc:
        raise SkillError(f"cannot write {path}: {exc}") from exc
    return {
        "name": stem,
        "path": str(path),
        "bytes": path.stat().st_size,
        "title": clean_title,
        "description": clean_description,
    }


def update(
    *,
    name: str,
    title: str,
    description: str,
    instructions: str,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Rewrite one **user** skill file. A native skill can never be reached here.

    The path is ``user_dir()/<name>.md`` and the name is validated against ``NAME``:
    a caller cannot address a file that is not a user skill, so "modify a skill
    shipped with UH" is not a permission question — it is not addressable at all.
    """
    stem = (name or "").strip().lower()
    if not NAME.match(stem):
        raise SkillError("the name becomes a file name: lowercase letters, digits, - and _ only")
    clean_title = (title or "").strip()[:MAX_TITLE]
    clean_description = (description or "").strip()[:MAX_DESCRIPTION]
    clean_instructions = (instructions or "").strip()[:MAX_INSTRUCTIONS]
    if not clean_title:
        raise SkillError("a skill needs a title")
    if not clean_instructions:
        raise SkillError("a skill needs instructions: a title alone teaches nothing")
    folder = user_dir(home)
    path = folder / f"{stem}.md"
    if not path.is_file():
        raise SkillError(f"{stem} is not a user skill: it cannot be modified")
    text = TEMPLATE.format(
        title=clean_title, description=clean_description, instructions=clean_instructions
    )
    try:
        path.write_bytes(text.replace(chr(13) + chr(10), chr(10)).encode("utf-8"))
    except OSError as exc:
        raise SkillError(f"cannot write {path}: {exc}") from exc
    return {
        "name": stem,
        "path": str(path),
        "bytes": path.stat().st_size,
        "title": clean_title,
        "description": clean_description,
    }


def delete(name: str, home: Optional[Path] = None) -> Dict[str, Any]:
    """Remove one **user** skill file. Native files are outside this folder by design."""
    stem = (name or "").strip().lower()
    if not NAME.match(stem):
        raise SkillError("the name becomes a file name: lowercase letters, digits, - and _ only")
    path = user_dir(home) / f"{stem}.md"
    if not path.is_file():
        raise SkillError(f"{stem} is not a user skill: it cannot be deleted")
    try:
        path.unlink()
    except OSError as exc:
        raise SkillError(f"cannot delete {path}: {exc}") from exc
    return {"name": stem, "deleted": True}


def duplicate(
    name: str, *, new_name: Optional[str] = None, home: Optional[Path] = None
) -> Dict[str, Any]:
    """Copy a user skill under a new name. The copy is independent from then on."""
    source = read_skill(name, home) or {}
    if not source or str(source.get("origin")) != "user":
        raise SkillError(f"{name} is not a user skill: it cannot be duplicated")
    stem = (new_name or f"{str(name).strip().lower()}-copie").strip().lower()
    return create(
        title=str(source.get("title") or name),
        description=str(source.get("description") or ""),
        instructions=str(source.get("instructions") or ""),
        name=stem,
        home=home,
    )


CAPABILITIES_HEADING = "## capacites"


def parse_capabilities(text: str) -> List[str]:
    """Les capacites declarees par un Skill, section ``## Capacités`` (facultative).

    Declaratif seulement : ce sont des identifiants de toolsets, jamais du code, et
    rien ici n'accorde un droit. Un nom inconnu est rendu tel quel — c'est l'appelant
    qui l'intersecte avec le catalogue réel, pour qu'aucun outil fantome ne puisse
    naitre d'une faute de frappe.
    """
    lines = (text or "").replace(chr(13) + chr(10), chr(10)).split(chr(10))
    found: List[str] = []
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("##"):
            inside = stripped.lower().startswith("## capacit")
            continue
        if not inside:
            continue
        if stripped.startswith(("-", "*")):
            name = stripped[1:].strip().split()[0] if stripped[1:].strip() else ""
            name = name.strip("`'\"")
            if name and name not in found:
                found.append(name)
    return found


def strip_capabilities(text: str) -> str:
    """Le corps sans la section ``## Capacites`` — rien d'autre n'est touche.

    On retire uniquement les lignes entre ce titre et le titre suivant : les autres
    sections, les titres, les listes et les retours a la ligne restent intacts. Sans
    cela, la liste des toolsets finirait dans les instructions envoyees au modele.
    """
    lines = (text or "").replace(chr(13) + chr(10), chr(10)).split(chr(10))
    kept: List[str] = []
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("##"):
            inside = stripped.lower().startswith("## capacit")
            if inside:
                continue
        if not inside:
            kept.append(line)
    return chr(10).join(kept)


def prompt_block(name: str, home: Optional[Path] = None) -> Optional[str]:
    """The block a turn receives when a skill is selected.

    Labelled as coming from the user, not from the system: the model must be able
    to tell an instruction the operator attached from the harness's own rules.
    ``None`` when the skill does not exist, so the caller can refuse with a name.
    """
    found = read_skill(name, home)
    if found is None:
        return None
    body = (found["instructions"] or found["text"] or "").strip()[:MAX_INSTRUCTIONS]
    if not body:
        return None
    return f"## Active skill: {found['title']} ({found['name']})\n\n{body}"


def duplicate_groups(
    home: Optional[Path] = None, threshold: float = 0.82
) -> List[List[Dict[str, Any]]]:
    """User skills that say the same thing, grouped. Native skills are read-only.

    Two skills are "the same" when their titles or their descriptions are close
    enough (difflib over lowercase text). Mechanical, no model: a judgement about
    *meaning* would need one, and a bad merge is worse than a duplicate.
    """
    from difflib import SequenceMatcher

    entries = [entry for entry in list_skills(home)["skills"] if entry["origin"] == "user"]
    seen: set[str] = set()
    groups: List[List[Dict[str, Any]]] = []
    for index, first in enumerate(entries):
        if first["name"] in seen:
            continue
        group = [first]
        for other in entries[index + 1 :]:
            if other["name"] in seen:
                continue
            left_title = str(first["title"]).strip().lower()
            right_title = str(other["title"]).strip().lower()
            left_description = str(first["description"]).strip().lower()
            right_description = str(other["description"]).strip().lower()
            ratio = SequenceMatcher(None, left_title, right_title).ratio()
            if left_description and right_description:
                # Two empty descriptions are "identical" to difflib and would merge
                # every undocumented skill into one. Only compare what exists.
                ratio = max(
                    ratio, SequenceMatcher(None, left_description, right_description).ratio()
                )
            if ratio >= threshold:
                group.append(other)
                seen.add(other["name"])
        if len(group) > 1:
            seen.add(first["name"])
            groups.append(group)
    return groups


def compress(
    groups: Sequence[Sequence[Dict[str, Any]]],
    *,
    home: Optional[Path] = None,
    write: bool = False,
) -> List[Dict[str, Any]]:
    """Merge each group into its longest member; keep the other files, don't eat them.

    A merge appends the others under a heading, writes the result over the keeper,
    and moves the merged files into ``skills/.merged``: nothing is deleted, so a
    bad merge is one ``mv`` away from being undone.
    """
    folder = user_dir(home)
    stash = folder / ".merged"
    report: List[Dict[str, Any]] = []
    for group in groups:
        keeper = max(group, key=lambda entry: int(entry["instructions_chars"]))
        merged = [str(entry["name"]) for entry in group if entry["name"] != keeper["name"]]
        report.append({"keep": keeper["name"], "merged": merged, "applied": bool(write)})
        if not write:
            continue
        target = Path(str(keeper["path"]))
        parts = [target.read_text(encoding="utf-8").rstrip()]
        pending: List[Path] = []
        for name in merged:
            source = folder / f"{name}.md"
            if not source.is_file():
                continue
            parts.append(
                f"\n\n## Merged from {name}\n\n{source.read_text(encoding='utf-8').strip()}"
            )
            pending.append(source)
        target.write_text("\n".join(parts) + "\n", encoding="utf-8")
        if pending:
            stash.mkdir(parents=True, exist_ok=True)
            for source in pending:
                source.replace(stash / source.name)
    return report


__all__ = [
    "MAX_DESCRIPTION",
    "MAX_INSTRUCTIONS",
    "MAX_TITLE",
    "NAME",
    "NATIVE_ROOT",
    "SkillError",
    "TEMPLATE",
    "create",
    "compress",
    "duplicate_groups",
    "list_skills",
    "native_dir",
    "parse",
    "prompt_block",
    "read_skill",
    "user_dir",
]
