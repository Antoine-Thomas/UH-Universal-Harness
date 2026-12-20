"""Lot 4 (P2) — panneau WebMIDI prouvé à l'écran avec un contrôleur simulé.

Aucun matériel : `navigator.requestMIDIAccess` est remplacé par un faux
MIDIAccess injecté avant le chargement de la page (`add_init_script`), qui
expose `__emitMidi`, `__connectMidiDevice` et `__disconnectMidiDevice`.
Les gestes vérifiés sont les seuls mappables : texte inséré dans le composer,
verrou du workspace, ancrage du dock, arrêt du flux — jamais un envoi, une
approbation, un consentement ni un changement de mode.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

FAKE_MIDI = r"""
(() => {
  const inputs = new Map();
  function makeInput(id, name) {
    return {
      id,
      name,
      manufacturer: "Test",
      type: "input",
      state: "connected",
      connection: "open",
      onmidimessage: null,
    };
  }
  inputs.set("mock-pad-1", makeInput("mock-pad-1", "Launchpad Mock"));
  const access = { inputs, outputs: new Map(), sysexEnabled: false, onstatechange: null };
  navigator.requestMIDIAccess = async () => access;
  function fire(port) {
    const event = { data: new Uint8Array(port.__bytes), timeStamp: performance.now() };
    if (typeof port.onmidimessage === "function") port.onmidimessage(event);
  }
  window.__emitMidi = (bytes) => {
    for (const port of inputs.values()) {
      port.__bytes = bytes;
      fire(port);
    }
  };
  window.__connectMidiDevice = (id, name) => {
    const port = makeInput(id, name);
    inputs.set(id, port);
    if (typeof access.onstatechange === "function") access.onstatechange({ port, type: "statechange" });
  };
  window.__disconnectMidiDevice = (id) => {
    const port = inputs.get(id);
    if (!port) return;
    port.state = "disconnected";
    inputs.delete(id);
    if (typeof access.onstatechange === "function") access.onstatechange({ port, type: "statechange" });
  };
})();
"""

NO_WEBMIDI = r"""
try {
  Object.defineProperty(Navigator.prototype, "requestMIDIAccess", {
    value: undefined,
    configurable: true,
  });
} catch (error) {}
"""


def open_page(browser, server, script: str = FAKE_MIDI):
    context = browser.new_context()
    context.add_init_script(script)
    page = context.new_page()
    page.goto(server.url, wait_until="domcontentloaded")
    page.wait_for_selector("#input", timeout=30000)
    page.wait_for_timeout(1500)
    return context, page


def open_midi(page) -> None:
    page.wait_for_selector("#splash", state="hidden", timeout=30000)
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
    page.click("#group-tools")
    page.click("#tab-midi")
    page.wait_for_selector("#midi-view", state="visible", timeout=20000)
    page.wait_for_selector("#midi-learn-list .midi-row", timeout=20000)


def row(page, label: str):
    return page.locator("#midi-learn-list .midi-row", has_text=label)


def learn(page, label: str, message: list[int]) -> None:
    target = row(page, label)
    target.locator("button", has_text="Apprendre").click()
    page.wait_for_function(
        "(label) => Array.from(document.querySelectorAll('#midi-learn-list .midi-row'))"
        ".some(r => r.textContent.includes(label) && r.textContent.includes('Appuyez sur un pad'))",
        arg=label,
        timeout=10000,
    )
    page.evaluate("(bytes) => window.__emitMidi(bytes)", message)
    page.wait_for_function(
        "(label) => { const r = Array.from(document.querySelectorAll('#midi-learn-list .midi-row'))"
        ".find(x => x.textContent.includes(label));"
        " return Boolean(r) && !r.textContent.includes('Appuyez sur un pad'); }",
        arg=label,
        timeout=10000,
    )


def stored_mapping(page) -> dict:
    raw = page.evaluate("() => window.localStorage.getItem('uh.midi.mapping.v1')")
    return json.loads(raw) if raw else {}


def registry(server) -> dict:
    target = Path(server.home) / "allowed_workspaces.json"
    return json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}


def test_without_webmidi_the_panel_says_so_without_an_error(browser, make_server) -> None:
    server = make_server()
    context, page = open_page(browser, server, NO_WEBMIDI)
    try:
        open_midi(page)
        page.click("#midi-enable")
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('non disponible')",
            timeout=10000,
        )
        status = page.eval_on_selector("#midi-status", "el => el.textContent")
        assert status == "WebMIDI non disponible ou refusé", status
        assert page.eval_on_selector(
            "#midi-status", "el => el.classList.contains('midi-status-error')"
        )
    finally:
        context.close()


def test_learn_and_trigger_composer_insert_and_debounce(browser, make_server) -> None:
    server = make_server()
    context, page = open_page(browser, server)
    try:
        open_midi(page)
        page.click("#midi-enable")
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('1 périphérique')",
            timeout=10000,
        )
        assert page.input_value("#midi-input") == "all", "défaut : tous les périphériques"

        # Apprendre une note sur composer:insert, taper le texte, déclencher.
        learn(page, "Insérer un texte prédéfini", [0x90, 60, 127])
        mapping = stored_mapping(page)
        assert mapping["composer:insert"] == {
            "type": "note",
            "channel": 1,
            "number": 60,
            "text": "",
        }, mapping
        row(page, "Insérer un texte prédéfini").locator(".midi-insert-input").fill("bonjour")
        assert stored_mapping(page)["composer:insert"]["text"] == "bonjour"

        page.evaluate("() => window.__emitMidi([0x90, 60, 127])")
        page.wait_for_function(
            "() => document.getElementById('input').value === 'bonjour'", timeout=10000
        )

        # Rafale de 3 appuis en 30 ms : un seul déclenchement (anti-rebond 120 ms).
        page.wait_for_timeout(160)
        page.evaluate(
            """async () => {
              window.__emitMidi([0x90, 60, 127]);
              await new Promise((resolve) => setTimeout(resolve, 15));
              window.__emitMidi([0x90, 60, 127]);
              await new Promise((resolve) => setTimeout(resolve, 15));
              window.__emitMidi([0x90, 60, 127]);
            }"""
        )
        page.wait_for_timeout(60)
        assert page.input_value("#input") == "bonjourbonjour"

        # Le relâchement (Note Off) ne déclenche rien, même après la fenêtre.
        page.wait_for_timeout(160)
        page.evaluate("() => window.__emitMidi([0x80, 60, 0])")
        page.wait_for_timeout(60)
        assert page.input_value("#input") == "bonjourbonjour"

        # Un appui légitime après la fenêtre repasse.
        page.evaluate("() => window.__emitMidi([0x90, 60, 127])")
        page.wait_for_function(
            "() => document.getElementById('input').value === 'bonjourbonjourbonjour'",
            timeout=10000,
        )
        activity = page.eval_on_selector("#midi-activity", "el => el.textContent")
        assert "Note 60" in activity, activity

        # Le mapping survit à un rechargement.
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_timeout(1200)
        open_midi(page)
        assert "Note 60" in row(page, "Insérer un texte prédéfini").inner_text()
    finally:
        context.close()


def test_workspace_lock_and_voice_dock_from_pads(browser, make_server) -> None:
    server = make_server()
    context, page = open_page(browser, server)
    try:
        open_midi(page)
        page.click("#midi-enable")
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('1 périphérique')",
            timeout=10000,
        )

        learn(page, "Verrouiller / déverrouiller le workspace", [0x90, 62, 127])
        page.evaluate("() => window.__emitMidi([0x90, 62, 127])")
        page.wait_for_function(
            "() => document.getElementById('workspace-lock').getAttribute('aria-pressed') === 'true'",
            timeout=15000,
        )
        assert registry(server).get("locked_path"), "le verrou doit être écrit côté serveur"

        page.wait_for_timeout(160)
        page.evaluate("() => window.__emitMidi([0x80, 62, 0])")
        page.wait_for_timeout(160)
        page.evaluate("() => window.__emitMidi([0x90, 62, 127])")
        page.wait_for_function(
            "() => document.getElementById('workspace-lock').getAttribute('aria-pressed') === 'false'",
            timeout=15000,
        )
        assert registry(server).get("locked_path") is None

        learn(page, "Ancrer / détacher le dock vocal", [0x90, 64, 127])
        assert "voice-docked" not in (page.eval_on_selector("#voice-cockpit", "el => el.className"))
        page.evaluate("() => window.__emitMidi([0x90, 64, 127])")
        page.wait_for_function(
            "() => document.getElementById('voice-cockpit').classList.contains('voice-docked')",
            timeout=10000,
        )
        page.wait_for_timeout(160)
        page.evaluate("() => window.__emitMidi([0x90, 64, 0])")
        page.wait_for_timeout(160)
        page.evaluate("() => window.__emitMidi([0x90, 64, 127])")
        page.wait_for_function(
            "() => !document.getElementById('voice-cockpit').classList.contains('voice-docked')",
            timeout=10000,
        )
    finally:
        context.close()


def test_cc_rising_edge_triggers_once_per_crossing(browser, make_server) -> None:
    server = make_server()
    context, page = open_page(browser, server)
    try:
        open_midi(page)
        page.click("#midi-enable")
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('1 périphérique')",
            timeout=10000,
        )
        learn(page, "Insérer un texte prédéfini", [0xB0, 24, 127])
        row(page, "Insérer un texte prédéfini").locator(".midi-insert-input").fill("z")
        page.wait_for_timeout(160)
        # Rampe d'un potentiomètre : traversée du seuil 64 puis valeurs hautes.
        for value in (10, 64, 90, 127):
            page.evaluate("(v) => window.__emitMidi([0xB0, 24, v])", value)
            page.wait_for_timeout(30)
        page.wait_for_function(
            "() => document.getElementById('input').value === 'z'", timeout=10000
        )
        page.wait_for_timeout(200)
        assert page.input_value("#input") == "z", "une seule traversée = une seule insertion"

        # Retour sous le seuil puis nouvelle traversée : nouveau déclenchement.
        page.evaluate("() => window.__emitMidi([0xB0, 24, 0])")
        page.wait_for_timeout(160)
        page.evaluate("() => window.__emitMidi([0xB0, 24, 64])")
        page.wait_for_function(
            "() => document.getElementById('input').value === 'zz'", timeout=10000
        )
    finally:
        context.close()


def test_hotplug_updates_the_select_and_falls_back_to_all(browser, make_server) -> None:
    server = make_server()
    context, page = open_page(browser, server)
    try:
        open_midi(page)
        page.click("#midi-enable")
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('1 périphérique')",
            timeout=10000,
        )
        page.select_option("#midi-input", "mock-pad-1")
        assert (
            page.evaluate("() => window.localStorage.getItem('uh.midi.input.v1')") == '"mock-pad-1"'
        )

        page.evaluate("() => window.__connectMidiDevice('mock-pedal-2', 'Sustain Pedal')")
        page.wait_for_function(
            "() => Array.from(document.querySelectorAll('#midi-input option'))"
            ".some(o => o.value === 'mock-pedal-2')",
            timeout=10000,
        )
        assert "2 périphérique(s)" in page.eval_on_selector("#midi-status", "el => el.textContent")
        assert page.input_value("#midi-input") == "mock-pad-1", "la sélection survit au hot-plug"

        page.evaluate("() => window.__disconnectMidiDevice('mock-pad-1')")
        page.wait_for_function(
            "() => !Array.from(document.querySelectorAll('#midi-input option'))"
            ".some(o => o.value === 'mock-pad-1')",
            timeout=10000,
        )
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('1 périphérique')",
            timeout=10000,
        )
        assert page.input_value("#midi-input") == "all", "repli sur Tous, pas d'id fantôme"
    finally:
        context.close()


def test_export_downloads_the_mapping_as_json(browser, make_server) -> None:
    server = make_server()
    context, page = open_page(browser, server)
    try:
        open_midi(page)
        page.click("#midi-enable")
        page.wait_for_function(
            "() => document.getElementById('midi-status').textContent.includes('1 périphérique')",
            timeout=10000,
        )
        learn(page, "Arrêter le flux (Stop)", [0x90, 66, 127])
        with page.expect_download(timeout=10000) as info:
            page.click("#midi-export")
        download = info.value
        assert download.suggested_filename == "uh-midi-mapping.json"
        payload = json.loads(Path(download.path()).read_text(encoding="utf-8"))
        assert payload["chat:stop"] == {"type": "note", "channel": 1, "number": 66, "text": ""}
    finally:
        context.close()
