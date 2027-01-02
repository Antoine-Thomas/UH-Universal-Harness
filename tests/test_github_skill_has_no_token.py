"""Le skill github ne doit jamais réapprendre à fabriquer un jeton.

Ce garde inspecte un dossier de compétences github **explicitement désigné** par
``HERMES_SKILLS_DIR`` (dossier contenant ``github/SKILL.md``, ou le skill
lui-même) et échoue si l'une des consignes interdites y réapparaît. Il existe
parce que la revue automatique des compétences a déjà réintroduit ces chemins
une fois : un fichier de compétence influence chaque session, donc une dérive y
est plus grave qu'un bug de code.

Pourquoi ces motifs précisément :

* ``~/.git-credentials`` / ``credential.helper store`` — lire ou écrire un jeton
  en clair contourne la règle « aucun push sans UH_PUSH_OK » : le crochet
  pre-push ne voit pas un ``curl`` avec jeton ;
* ``GITHUB_TOKEN=`` — extraire le jeton d'un fichier d'environnement, c'est le
  même contournement par un autre chemin ;
* ``Authorization: token`` — un appel HTTP qui porte le jeton à la main ;
* ``gh pr merge`` sans ``(opérateur)`` — l'agent ne fusionne jamais : c'est
  l'opérateur, dans l'interface web.

Isolation (GO100-B) : ce test lisait auparavant les compétences installées dans
le home de la machine (``~/AppData/Local/hermes/skills``, ``~/.hermes/skills``…).
Ce n'était pas déterministe — la CI sautait faute de dossier, tandis qu'un poste
avec une compétence locale rédigée pour l'opérateur faisait échouer la suite et
bloquait le push. Désormais le défaut est **sauté** ; un dossier explicite est
nécessaire, et les contre-épreuves ci-dessous construisent leurs propres skills
(sain, piégé) dans ``tmp_path``.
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
    """Le dossier du skill github désigné par ``HERMES_SKILLS_DIR``, sinon ``None``.

    Aucune recherche dans le home de la machine : le résultat ne dépend que de
    l'environnement explicite du lanceur (CI ou test qui construit ses fixtures).
    """
    override = os.environ.get("HERMES_SKILLS_DIR", "").strip()
    if not override:
        return None
    candidates = [Path(override) / "github", Path(override)]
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
        pytest.skip("aucun skill github explicitement désigné (HERMES_SKILLS_DIR)")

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


def _write_skill(directory: Path, *, reference: str) -> Path:
    root = directory / "github"
    (root / "references").mkdir(parents=True)
    (root / "SKILL.md").write_text("---\nname: github\n---\n", encoding="utf-8")
    (root / "references" / "pr-landing-gates.md").write_text(reference, encoding="utf-8")
    return root


def test_the_default_guard_ignores_the_users_installed_skills(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """GO100-B : un skill piégé dans le home de l'utilisateur ne fait plus échouer le garde.

    Reproduit le blocage GO100 : ``~/AppData/Local/hermes/skills/github`` contenait
    « gh pr merge » sans la mention (opérateur), le test lisait ce dossier et la
    suite devenait rouge sur un poste, verte en CI.
    """
    home = tmp_path / "home"
    poisoned = home / "AppData" / "Local" / "hermes" / "skills"
    _write_skill(poisoned, reference="gh pr merge 7 --squash\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)

    assert skill_root() is None, "le défaut ne lit plus les compétences du home"
    with pytest.raises(pytest.skip.Exception):
        test_the_github_skill_never_teaches_a_token()


def test_an_explicit_external_skill_with_the_forbidden_phrase_is_caught(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Non-régression : un skill EXTERNE piégé, désigné explicitement, est détecté."""
    external = tmp_path / "external_skills"
    _write_skill(external, reference="gh pr merge 42 --merge\n")
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(external))

    root = skill_root()
    assert root == external / "github"
    found = offences(root)
    assert any("gh pr merge" in item and "sans (opérateur)" in item for item in found)
    with pytest.raises(AssertionError):
        test_the_github_skill_never_teaches_a_token()


def test_a_compliant_external_skill_passes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Un skill externe conforme (mention (opérateur) présente) ne déclenche rien."""
    external = tmp_path / "external_ok"
    _write_skill(
        external,
        reference="gh pr merge 42 --merge (opérateur)\n",
    )
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(external))

    test_the_github_skill_never_teaches_a_token()  # ne lève pas : conforme
