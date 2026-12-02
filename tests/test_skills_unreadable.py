"""A-1 — un Skill illisible ne fait pas tomber la liste.

Mesure du 01/12 : `_entry` n'interceptait que ``OSError`` ; un ``.md`` non UTF-8
levait ``UnicodeDecodeError`` (un ``ValueError``) à travers ``list_skills`` puis la
route ``/api/skills`` → 500, panneau vide. Deux défauts voisins mesurés le même
jour : un BOM UTF-8 (Notepad) faisait perdre le titre, et aucun plafond n'évitait
de lire un fichier de plusieurs mégaoctets avant de le tronquer.

Ces tests fixent le comportement cible : la liste ne lève jamais, l'entrée
illisible reste **visible** avec sa raison, la lecture individuelle lève une
``SkillError`` typée, le BOM est retiré, et le plafond est vérifié sur ``stat()``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from uh import skills

MAX = skills.MAX_SKILL_BYTES


def write(folder: Path, name: str, data: bytes) -> Path:
    path = folder / f"{name}.md"
    path.write_bytes(data)
    return path


@pytest.fixture()
def home(tmp_path: Path) -> Path:
    (tmp_path / "skills").mkdir()
    return tmp_path


def test_a_latin1_skill_does_not_break_the_list(home: Path) -> None:
    write(home / "skills", "casse", "café au lait".encode("latin-1"))
    write(home / "skills", "propre", b"# Propre\n\n> ok\n\n## Instructions\n\ncorps\n")

    listing = skills.list_skills(home=home)

    assert listing["user"] == 2, "l'entree illisible reste listee"
    by_name = {entry["name"]: entry for entry in listing["skills"]}
    assert by_name["casse"]["unreadable"], "la raison doit etre visible"
    assert "utf" in by_name["casse"]["unreadable"].lower()
    assert by_name["propre"]["unreadable"] == ""
    assert by_name["propre"]["title"] == "Propre"


def test_an_unreadable_entry_keeps_the_fields_the_panel_needs(home: Path) -> None:
    path = write(home / "skills", "casse", b"\xff\xfe\x00broken")
    entry = next(
        item for item in skills.list_skills(home=home)["skills"] if item["name"] == "casse"
    )

    assert entry["path"] == str(path)
    assert entry["bytes"] == path.stat().st_size
    assert entry["origin"] == "user"
    assert entry["capabilities"] == []
    assert entry["instructions_chars"] == 0
    assert entry["title"], "un titre de repli evite une ligne vide dans le panneau"


def test_reading_an_unreadable_skill_is_a_typed_error(home: Path) -> None:
    write(home / "skills", "casse", b"\xff\xfe\x00broken")

    with pytest.raises(skills.SkillError) as caught:
        skills.read_skill("casse", home=home)

    assert "utf" in str(caught.value).lower()


def test_a_skill_over_the_cap_is_not_read(home: Path) -> None:
    big = b"# Gros\n\n" + b"x" * MAX
    write(home / "skills", "gros", big)
    entry = next(item for item in skills.list_skills(home=home)["skills"] if item["name"] == "gros")

    assert entry["unreadable"], "un fichier au-dela du plafond est signale"
    assert "volumineux" in entry["unreadable"].lower()

    with pytest.raises(skills.SkillError):
        skills.read_skill("gros", home=home)


def test_a_bom_does_not_hide_the_title(home: Path) -> None:
    write(home / "skills", "bom", "\ufeff# Titre BOM\n\n> desc\n".encode("utf-8"))

    entry = next(item for item in skills.list_skills(home=home)["skills"] if item["name"] == "bom")
    full = skills.read_skill("bom", home=home) or {}

    assert entry["unreadable"] == ""
    assert entry["title"] == "Titre BOM"
    assert entry["description"] == "desc"
    assert full["instructions"].startswith("\n") is False
    assert "\ufeff" not in full["instructions"]


def test_a_valid_skill_is_unchanged(home: Path) -> None:
    write(
        home / "skills",
        "propre",
        b"# Propre\n\n> une ligne\n\n## Capacites\n\n- file\n\n## Instructions\n\ncorps\n",
    )

    listing = skills.list_skills(home=home)
    entry = listing["skills"][0]

    assert entry["title"] == "Propre"
    assert entry["description"] == "une ligne"
    assert entry["capabilities"] == ["file"]
    assert entry["instructions_chars"] > 0
    assert "corps" in (skills.read_skill("propre", home=home) or {})["instructions"]


def test_an_empty_and_a_crlf_skill_still_work(home: Path) -> None:
    write(home / "skills", "vide", b"")
    write(home / "skills", "crlf", b"# CRLF\r\n\r\ntexte\r\n")

    listing = {entry["name"]: entry for entry in skills.list_skills(home=home)["skills"]}

    assert listing["vide"]["unreadable"] == ""
    assert listing["crlf"]["title"] == "CRLF"
