"""Cockpit vocal : garde-fous source (aucune dépendance, CSP, repli français).

Ce qui est vérifié ici tient au contrat du dépôt : une fonctionnalité visible dans
l'UI existe déjà en modules natifs (pas de build, pas de CDN), son module ne lit pas
l'état global (voir ``test_static_modules.py``) et ses pannes ont une phrase française
sans casser le chat texte. Le rendu réel est prouvé par
``tests/e2e/test_voice_cockpit.py`` (clics, canvas, plein écran, Stop).
"""

from __future__ import annotations

from pathlib import Path

from _static_source import css_text, html_text, script_text

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "uh" / "web" / "static"
VOICE = STATIC / "voice.js"


def test_the_entry_button_sits_next_to_attach_in_the_composer() -> None:
    html = html_text()
    assert 'id="voice-open"' in html, "le bouton d'ouverture du cockpit vocal manque"
    composer = html.split('id="composer"', 1)[1].split("</form>", 1)[0]
    assert 'id="voice-open"' in composer
    assert composer.index('id="plus-menu"') < composer.index('id="voice-open"'), (
        "le cockpit se place à côté de « Joindre des fichiers »"
    )


def test_the_modal_is_a_dialog_with_a_canvas_thread_and_fullscreen_button() -> None:
    html = html_text()
    modal = html.split('id="voice-cockpit"', 1)[1]
    opening = modal.split(">", 1)[0]
    assert 'role="dialog"' in opening
    assert 'aria-modal="true"' in opening
    assert 'aria-labelledby="voice-title"' in opening
    for element in (
        'id="voice-canvas"',
        'id="voice-thread"',
        'id="voice-fullscreen"',
        'id="voice-mode-bubble"',
        'id="voice-mode-curve"',
        'id="voice-talk"',
        'id="voice-send"',
        'id="voice-mute"',
        'id="voice-tts"',
        'id="voice-stop"',
        'id="voice-caption-toggle"',
    ):
        assert element in modal, f"{element} absent de la modale vocale"


def test_the_modal_is_hidden_by_rule_not_only_by_attribute() -> None:
    """Même piège que la modale d'attachement : `display:flex` écraserait `hidden`."""
    css = css_text()
    assert ".voice-backdrop[hidden], .voice-cockpit[hidden] { display: none; }" in css
    assert ".voice-cockpit.voice-full" in css, "le mode plein écran est une classe CSS"
    assert ".voice-cockpit .voice-btn:focus-visible" in css, "focus clavier visible"
    assert ".voice-msg-user" in css and ".voice-msg-assistant" in css


def test_fullscreen_expands_the_window_and_keeps_the_thread_visible() -> None:
    css = css_text()
    block = css.split(".voice-cockpit.voice-full {", 1)[1].split("}", 1)[0]
    assert "width: 100vw" in block and "height: 100vh" in block
    full_thread = css.split(".voice-cockpit.voice-full .voice-thread", 1)[1].split("}", 1)[0]
    assert "max-height: none" in full_thread and "min-height" in full_thread


def test_the_module_is_wired_not_merely_defined() -> None:
    script = script_text()
    assert 'from "./voice.js"' in script
    assert "createVoiceCockpit({" in script
    assert "voiceCockpit.wire();" in script, "wire() doit être appelé au démarrage"
    assert "voiceCockpit.onToken();" in script, "le flux de tokens anime la courbe IA"
    assert "voiceCockpit.onAnswerDone(assistantText);" in script
    assert "voiceCockpit.onTurnEnd();" in script


def test_the_visualisation_is_original_canvas_and_web_audio() -> None:
    code = VOICE.read_text(encoding="utf-8")
    for symbol in (
        "requestAnimationFrame",
        "devicePixelRatio",
        "createAnalyser",
        "getByteTimeDomainData",
        "getByteFrequencyData",
        "SpeechRecognition",
        "speechSynthesis",
        "getUserMedia",
    ):
        assert symbol in code, f"{symbol} manque au cockpit vocal"
    assert "#2dd4bf" in code, "teinte émeraude de la voix utilisateur"
    assert "#fdc502" in code, "teinte dorée de la voix de l'IA"
    assert "drawBubble" in code and "drawCurve" in code


def test_the_cockpit_stays_zero_dependency_and_csp_clean() -> None:
    code = VOICE.read_text(encoding="utf-8")
    assert "http://" not in code and "https://" not in code, "aucune ressource distante"
    assert "cdn" not in code.lower()
    assert "innerHTML" not in code, "le texte transcrit est du texte, jamais du balisage"
    assert "eval(" not in code and "new Function(" not in code
    assert "document.write(" not in code


def test_the_fallbacks_are_french_and_leave_the_text_chat_usable() -> None:
    code = VOICE.read_text(encoding="utf-8")
    assert "La reconnaissance vocale n'est pas disponible dans ce navigateur" in code
    assert "Micro refusé" in code
    assert "Le chat texte reste utilisable" in code


def test_the_thread_mirror_reads_text_only() -> None:
    code = VOICE.read_text(encoding="utf-8")
    section = code.split("function mirrorThread() {", 1)[1].split("function scheduleMirror", 1)[0]
    assert "textContent" in section
    assert "innerHTML" not in section
