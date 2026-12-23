"""Lot 4 (P2) — gardes source du panneau WebMIDI.

Un pad est un geste physique qui se heurte : il ne doit appeler que des actions
réversibles, et le module ne doit parler à personne (ni serveur, ni outil, ni
approbation, ni consentement, ni changement de mode). Ces gardes lisent le texte
écrit par `midi.js`, la liste blanche, et son câblage dans `app.js`.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "uh" / "web" / "static"
MIDI = STATIC / "midi.js"
APP = STATIC / "app.js"
INDEX = STATIC / "index.html"

#: Les seules actions qu'un pad peut déclencher — réversibles, jamais un envoi.
REVERSIBLE_ACTIONS = {
    "voice:talk",
    "voice:dock",
    "chat:stop",
    "composer:insert",
    "workspace:lock-toggle",
}


def _code(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"^\s*//[^\n]*$", "", text, flags=re.M)


def test_the_whitelist_is_exactly_the_reversible_actions() -> None:
    text = MIDI.read_text(encoding="utf-8")
    block = text.split("export const ALLOWED_ACTIONS = [", 1)[1].split("];", 1)[0]
    ids = set(re.findall(r'id:\s*"([a-z]+:[a-z-]+)"', block))
    assert ids == REVERSIBLE_ACTIONS, f"la liste blanche a bougé : {sorted(ids)}"


def test_midi_js_never_forbids_itself_to_forbid() -> None:
    code = _code(MIDI)
    for pattern in (
        r"fetch\s*\(",
        r"XMLHttpRequest",
        r"WebSocket",
        r"api\s*\(",
        r"approv\w*",
        r"consent\w*",
        r"\bmodes?\b",
        r"tool_?call",
        r"/api/",
    ):
        assert not re.search(pattern, code), f"midi.js contient {pattern}"


def test_sysex_is_disabled_and_requested_on_the_click_only() -> None:
    code = _code(MIDI)
    assert "requestMIDIAccess({ sysex: false })" in code
    # L'appel vit dans requestAccess, branché sur le bouton #midi-enable ; pas d'appel
    # au chargement du module (aucun requestMIDIAccess hors de cette fonction).
    assert code.count("requestMIDIAccess") == 2, "un test d'existence + un appel"


def test_midi_module_has_no_global_and_no_inline_hook() -> None:
    code = _code(MIDI)
    assert not re.search(r"\bwindow\.\w+\s*=(?!=)", code), "aucune globale publiée"
    assert "state." not in code, "le module ne lit pas l'état de l'application"
    assert "innerHTML" not in code
    for forbidden in ("onclick", "style=", "eval(", "new Function(", "document.write("):
        assert forbidden not in code, forbidden


def test_app_wires_the_module_to_the_five_actions_and_a_visible_tab() -> None:
    script = APP.read_text(encoding="utf-8")
    assert 'from "./midi.js"' in script
    assert "createMidiPanel({" in script
    for action in REVERSIBLE_ACTIONS:
        assert f'"{action}"' in script, action
    assert "midiPanel.wire();" in script
    loader = script.split("function loadPanelContent(name) {", 1)[1].split("\n// --- character", 1)[
        0
    ]
    assert 'if (name === "midi") return Promise.resolve(midiPanel.load());' in loader
    tab = script.split("function showPanelTab(name) {", 1)[1].split(
        "\nfunction loadPanelContent", 1
    )[0]
    assert "loadPanelContent(name).catch" in tab, (
        "le changement d'onglet passe par la table partagée"
    )
    assert '["midi", "midi-view"]' in script
    assert '$("tab-midi").addEventListener' in script
    assert '"midi"' in script.split("const PANEL_TABS = new Set([", 1)[1].split("])", 1)[0]

    html = INDEX.read_text(encoding="utf-8")
    pool = html[html.index('id="panel-pool"') : html.index('id="panel-subtabs"')]
    assert 'id="tab-midi"' in pool
    assert 'id="midi-view"' in html
    for identifier in (
        "midi-enable",
        "midi-input",
        "midi-status",
        "midi-learn-list",
        "midi-export",
    ):
        assert f'id="{identifier}"' in html, identifier
