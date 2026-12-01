"""Le skill github ne doit jamais réapprendre à fabriquer un jeton.

Ce test lit les fichiers du skill `github` installé sur la machine (ou le dossier
désigné par ``HERMES_SKILLS_DIR``) et échoue si l'une des consignes interdites y
réapparaît. Il existe parce que la revue automatique des compétences a déjà
réintroduit ces chemins une fois : un fichier de compétence influence chaque
session, donc une dérive y est plus grave qu'un bug de code.

Pourquoi ces motifs précisément :

* ``~/.git-credentials`` / ``credential.helper store`` — lire ou écrire un jeton
  en clair contourne la règle « aucun push sans UH_PUSH_OK » : le crochet
  pre-push ne voit pas un ``curl`` avec jeton ;
* ``GITHUB_TOKEN=`` — extraire le jeton d'un fichier d'environnement, c'est le
  même contournement par un autre chemin ;
* ``Authorization: token`` — un appel HTTP qui porte le jeton à la main ;
* ``gh pr merge`` sans ``(opérateur)`` — l'agent ne fusionne jamais : c'est
  l'opérateur, dans l'interface web.

Le test est **sauté** quand le dossier des compétences est absent : la CI du
dépôt n'a pas à installer les compétences de la machine pour tourner.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterator, List, Tuple

import pytest

#: Motifs interdits, et ce qu'ils feraient s'ils revenaient.
FORBIDDEN: Tuple[Tuple[str, str], ...] = (
    ("git-credentials", "lit un jeton en clair dans un fichier git"),
    ("credential.helper store", "écrit le jeton en clair dans le gitconfig global"),
    ("GITHUB_TOKEN=", "extrait un jeton d'un fichier d'environnement"),
    ("Authorization: token", "porte le jeton dans une requête HTTP écrite à la main"),
)

SUFFIXES = (".md", ".sh", ".bash", ".py")


def skill_root() -> Path | None:
    """Le dossier du skill github, ou ``None`` s'il n'existe pas sur cette machine."""
    override = os.environ.get("HERMES_SKILLS_DIR")
    candidates: List[Path] = []
    if override:
        candidates.append(Path(override) / "github")
        candidates.append(Path(override))
    home = Path.home()
    candidates += [
        home / "AppData" / "Local" / "hermes" / "skills" / "github",
        home / ".hermes" / "skills" / "github",
        home / ".config" / "hermes" / "skills" / "github",
    ]
    for candidate in candidates:
        if (candidate / "SKILL.md").is_file():
            return candidate
    return None


def files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in SUFFIXES:
            yield path


def offences(root: Path) -> List[str]:
    found: List[str] = []
    for path in files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:  # pragma: no cover - unreadable file on this host
            found.append(f"{path}: illisible ({exc})")
            continue
        relative = path.relative_to(root)
        for line_number, line in enumerate(text.splitlines(), 1):
            for pattern, why in FORBIDDEN:
                if pattern in line:
                    found.append(f"{relative}:{line_number} « {pattern} » — {why}")
            if "gh pr merge" in line and "(opérateur)" not in line:
                found.append(
                    f"{relative}:{line_number} « gh pr merge » sans (opérateur) — "
                    "l'agent ne fusionne jamais"
                )
    return found


def test_the_github_skill_never_teaches_a_token() -> None:
    root = skill_root()
    if root is None:
        pytest.skip("aucun dossier de compétences github sur cette machine")

    found = offences(root)

    assert not found, "le skill github réapprend à fabriquer un jeton :\n" + "\n".join(found)


def test_the_test_itself_sees_a_known_bad_file(tmp_path: Path) -> None:
    """Contre-épreuve interne : un faux skill avec un jeton doit être détecté.

    Sans ce test, une erreur dans ``offences`` (mauvais suffixe, mauvais dossier)
    rendrait le garde silencieusement vert — c'est le piège que la contre-épreuve
    du 24/11 avait déjà attrapé une fois sur un plafond d'octets.
    """
    fake = tmp_path / "github"
    (fake / "references").mkdir(parents=True)
    (fake / "SKILL.md").write_text("# faux skill\n", encoding="utf-8")
    (fake / "references" / "auth.md").write_text(
        "GITHUB_TOKEN=$(grep github.com ~/.git-credentials)\n"
        'curl -H "Authorization: token $GITHUB_TOKEN" https://api.github.com/user\n'
        "puis gh pr merge 12 --rebase\n",
        encoding="utf-8",
    )

    found = offences(fake)

    assert any("git-credentials" in item for item in found)
    assert any("Authorization: token" in item for item in found)
    assert any("gh pr merge" in item for item in found)
    assert not re.search(r"^\s*$", "\n".join(found)), "chaque offense doit être nommée"
