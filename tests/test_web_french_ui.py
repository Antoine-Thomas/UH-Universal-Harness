"""L'interface parle français : les restes d'anglais visibles sont mesurés, pas promis.

Le lot E du 23/11 listait des chaînes anglaises lues par l'opérateur (panneau
Fournisseurs, champ de saisie, quelques états vides). Ce fichier tient la ligne :
chaque phrase bannie est absente du HTML et du JS servis, et la phrase française qui
la remplace est présente.

Portée : les textes VISIBLES (contenu, placeholder, titre, libellé d'accessibilité).
Les commentaires de code restent en anglais — c'est la convention du dépôt, et les
confondre ferait un test qui rougit sur une phrase que personne ne lit.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

from _static_source import script_text
from _visible_text import (
    all_visible_strings,
    js_visible_strings,
    served_js_modules,
)

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "uh" / "web" / "static"
APP = STATIC / "app.js"
INDEX = STATIC / "index.html"

#: Les phrases anglaises relevées le 23/11, plus celles trouvées en balayant les
#: littéraux servis. Une chaîne qui revient dans le HTML ou le JS fait rougir ici.
BANNED = (
    "Ask UH",
    "Ctrl/Cmd-K for commands",
    "drop a file here",
    "Allow remote (free) providers",
    "I understand and consent",
    "Test connection",
    "Test routing",
    "keys are write-only",
    "key entry needs a loopback bind",
    "no model configured",
    "in chain",
    "Name a folder",
    "Resize the sessions column",
    "Resize the configuration column",
    "Drag to resize",
    "Toggle theme",
    "Terminal toolset is ENABLED",
    "key state unavailable",
    "no reason given",
    "no notes in this wiki",
    "no wiki found",
    "the file exists but has no content",
    "not applied to the turn",
    "no chain: UHB did not plan this turn",
    "the RAG service is not running",
    "search the wiki, MEMORY.md and the sessions",
    "SIYUAN_TOKEN not set",
    "SiYuan rejected the token",
    "no block for this path",
    "open a session first",
    "no match",
    "no hit",
    "not built",
    "key(s)",
    "UH runs remote on this device",
    "MEMORY.md not created yet",
    "RAG not built yet",
    "No local model fits here",
    "UHB offline",
    "UHB was not consulted",
    "attachment refused",
)


def _served() -> tuple[str, str]:
    return script_text(), INDEX.read_text(encoding="utf-8")


def test_no_visible_english_phrase_survives_in_the_served_ui() -> None:
    script, page = _served()
    for phrase in BANNED:
        assert phrase not in script, f"anglais visible dans app.js : {phrase!r}"
        assert phrase not in page, f"anglais visible dans index.html : {phrase!r}"


def test_the_replacements_are_the_french_ones() -> None:
    """Une phrase bannie ne doit pas disparaître : elle doit être remplacée, et lisible."""
    script, page = _served()
    expected = {
        "page": "Demandez à UH…",
        "script": "Autoriser les fournisseurs distants (gratuits)",
    }
    assert expected["page"] in page
    for phrase in (
        "Les clés sont en écriture seule",
        "Lecture seule : la saisie d'une clé exige une écoute en loopback",
        "Je comprends et je consens",
        "Tester la connexion",
        "aucun modèle configuré",
        "dans la chaîne",
        "Tester le routage",
        "ouvrez d'abord une session",
        'keyField(form, "clé"',
        'keyField(form, "compte"',
        'keyField(form, "jeton"',
    ):
        assert phrase in script, f"remplacement absent : {phrase!r}"


def test_the_english_words_that_stay_are_product_names() -> None:
    """« Ollama », « UHB », « RAG », « SiYuan » sont des noms : ils ne se traduisent pas."""
    script, page = _served()
    for name in ("Ollama", "UHB", "RAG", "SiYuan", "MEMORY.md"):
        assert name in script or name in page


# --------------------------------------------------------------------------- #
# Garde étendu à tous les textes visibles servis (pas aux commentaires, URL,
# sélecteurs ni identifiants internes).
# --------------------------------------------------------------------------- #

VISIBLE_BANNED_PHRASES = (
    "Loading Universal Harness",
    "Context estimate (characters / 4)",
    "Command…",
    "List active toolsets",
    "List commands",
    "importing…",
    "imported ",
    "saved ",
    "Download",
    "starting…",
    "searching…",
    "select a note",
    "Reload RAG",
    "Load blocks",
    "path (hpath filter)",
    "path filter",
    "block(s)",
    "context ",
    "Git & runs",
    "second brain",
    "Second brain",
    "l'onglet Models",
    "clique Stop",
    "cliquez Stop",
    "flux (Stop)",
    "Ollama est optionnel. UH ne le telecharge",
)

VISIBLE_BANNED_EXACT_LABELS = frozenset(
    {
        "Commands",
        "Command",
        "Command…",
        "Stop",
        "Download",
        "Models",
        "Providers",
        "Second brain",
        "Memory",
        "Decision",
        "installed",
        "yes",
        "no",
    }
)

# UX 2B-2 owns PANE_TITLES (detached-window titles and removal of the stale
# providers entry). UX 2B-1 leaves that object at its base value, so the
# English titles it still serves are explicit deferred exceptions; the guard
# checks them again once 2B-2 replaces this constant.
DEFERRED_PANE_TITLES = frozenset(
    {
        "Clé API",
        "IA locale",
        "Providers",
        "Models",
        "Second brain",
        "Memory",
        "Decision",
        "Télémétrie",
        "Données",
    }
)


TUTOIEMENT_PATTERNS = (
    re.compile(r"\btu\b", re.IGNORECASE),
    re.compile(r"\btoi\b", re.IGNORECASE),
    re.compile(r"\btes\b", re.IGNORECASE),
    re.compile(r"\bt['’](?=[aeiouyàâäéèêëîïôöùûü])", re.IGNORECASE),
    re.compile(
        r"\b(?:ton brouillon|ton message|ton éditeur|ton accord|ton compte|"
        r"à ta place|toute ta vie|te demande ton accord)\b",
        re.IGNORECASE,
    ),
)

TUTOIEMENT_IMPERATIVE = re.compile(
    r"(?i)(?:^|[:;—]\s*)"
    r"(choisis|réessaie|réponds|attends|prends|recharge|relis|glisse|dépose|"
    r"ouvre|reviens|corrige|regarde|essaie|renvoie|colle|sélectionne|vérifie|clique)\b"
)

TUTOIEMENT_EXACT_PHRASES = (
    "Réessaie, ou choisis",
    "Ouvre l'URL",
    "ou dépose le fichier",
    "reviens ensuite ici",
    "attends sa fin",
    "relis le diff",
    "commit toi-même",
    "corrige-le",
    "Réponds comme un architecte",
)


def _tutoiement_hits(text: str) -> list[str]:
    hits = [pattern.pattern for pattern in TUTOIEMENT_PATTERNS if pattern.search(text)]
    match = TUTOIEMENT_IMPERATIVE.search(text)
    if match:
        hits.append(f"impératif: {match.group(1)}")
    for phrase in TUTOIEMENT_EXACT_PHRASES:
        if phrase.casefold() in text.casefold():
            hits.append(f"phrase: {phrase}")
    return hits


def _deferred_pane_title_counts() -> Counter[str]:
    """Compter les valeurs de PANE_TITLES, sans blanchir les mêmes mots ailleurs."""
    match = re.search(r"const PANE_TITLES = \{([^}]*)\};", script_text("app.js"), re.S)
    if not match:
        return Counter()
    return Counter(re.findall(r'"([^"]*)"', match.group(1)))


def _visible_language_violations() -> list[str]:
    violations: list[str] = []
    deferred = _deferred_pane_title_counts()
    for source, text in all_visible_strings():
        stripped = text.strip()
        if source == "app.js" and stripped in DEFERRED_PANE_TITLES and deferred[stripped] > 0:
            deferred[stripped] -= 1
            continue
        for phrase in VISIBLE_BANNED_PHRASES:
            if phrase in text:
                violations.append(f"{source}: anglais {phrase!r} dans {text[:120]!r}")
        if stripped in VISIBLE_BANNED_EXACT_LABELS:
            violations.append(f"{source}: libellé anglais {stripped!r}")
        for hit in _tutoiement_hits(text):
            violations.append(f"{source}: tutoiement {hit} dans {text[:120]!r}")
    return violations


def test_visible_text_helper_covers_every_served_static_module() -> None:
    """Le garde couvre tous les scripts servis sans modifier _static_source.MODULES."""
    assert set(served_js_modules()) == {path.name for path in STATIC.glob("*.js")}


def test_visible_text_helper_extracts_strings_and_ignores_js_comments(tmp_path: Path) -> None:
    sample = tmp_path / "sample.js"
    sample.write_text(
        "// Choisis d'abord le binaire\n"
        "/* ton brouillon est gardé */\n"
        'const message = "Choisissez un type";\n'
        "const salutation = `Bonjour ${'vous'}`;\n",
        encoding="utf-8",
    )
    extracted = js_visible_strings(sample)
    assert "Choisissez un type" in extracted
    assert "Bonjour " in extracted
    assert "vous" in extracted
    assert "Choisis d'abord le binaire" not in extracted
    assert not any("brouillon" in value for value in extracted)


def test_tutoiement_guard_ignores_legitimate_sentences() -> None:
    allowed = (
        "bouton",
        "data",
        "texte",
        "territoire",
        "total",
        "testing",
        "montant",
        "le ton de la réponse",
        "ce bouton ouvre le panneau",
        "UH vérifie le jeton",
        "Ce bouton recharge l'affichage…",
        "la garde",
        "la colle",
        "Choisissez un type",
        "Glissez vos fichiers",
        "Caractère / rôle : la posture et le ton de la réponse. "
        "Ne change ni les skills ni les outils.",
        "Le bouton ouvre le site officiel",
    )
    for sample in allowed:
        assert _tutoiement_hits(sample) == [], f"faux positif sur {sample!r}"


def test_tutoiement_guard_flags_real_tutoiement_forms() -> None:
    assert _tutoiement_hits("ce que tu utilises")
    assert _tutoiement_hits("UH n'installe pas Ollama à ta place")
    assert _tutoiement_hits("Choisis d'abord le binaire et le modèle ci-dessous.")
    assert _tutoiement_hits("Aucun modèle téléchargé : prends le plus petit")
    assert not _tutoiement_hits("Choisissez d'abord le binaire et le modèle ci-dessous.")


def test_no_visible_english_phrase_or_tutoiement_survives() -> None:
    violations = _visible_language_violations()
    assert not violations, f"{len(violations)} violations de langue visibles :\n" + "\n".join(
        violations
    )


def test_deferred_pane_titles_do_not_hide_a_second_visible_occurrence(monkeypatch) -> None:
    module = sys.modules[__name__]
    monkeypatch.setattr(
        module, "all_visible_strings", lambda: [("app.js", "Models"), ("app.js", "Models")]
    )
    monkeypatch.setattr(module, "_deferred_pane_title_counts", lambda: Counter({"Models": 1}))
    violations = _visible_language_violations()
    assert any("'Models'" in item for item in violations)


def test_palette_uses_french_help_with_english_fallback_for_non_registry_commands() -> None:
    app = script_text("app.js")
    assert "command.help_fr || command.help" in app
    assert "renderPalette" in app
