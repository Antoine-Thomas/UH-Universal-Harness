"""Cockpit vocal, prouvé par ce que la page calcule et affiche.

Ce fichier pilote la vraie fenêtre : ouverture de la modale indépendante, bascule
Bulle / Courbe synthétique, plein écran avec la discussion visible, envoi automatique
sur une phrase finale, voix de l'IA coupée par Stop, et repli propre quand la
reconnaissance vocale ou le micro manquent.

Aucun périphérique n'est requis : la reconnaissance vocale et la synthèse sont des
doubles injectés par `add_init_script`, et le micro est un flux réel fabriqué par Web
Audio (oscillateur -> MediaStreamDestination), donc l'AnalyserNode reçoit un vrai
signal. Le tour de chat est canné au niveau réseau, comme `test_error_then_done.py`.

    pytest -o addopts="" -m e2e tests/e2e/test_voice_cockpit.py -q
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

MODAL = "#voice-cockpit"

#: Doubles de la plateforme : synthèse qui ne rend jamais la main (prouve Stop),
#: reconnaissance pilotée par `window.__say`, micro = vrai flux Web Audio.
FAKE_ENGINE = """
() => {
  window.__spoken = [];
  window.__cancelled = 0;
  window.__recStarts = 0;
  window.SpeechSynthesisUtterance = function (text) {
    this.text = text;
    this.lang = "";
    this.voice = null;
  };
  const synth = {
    getVoices: () => [{ name: "Voix française locale", lang: "fr-FR", localService: true }],
    addEventListener: () => {},
    removeEventListener: () => {},
    speak: (line) => { window.__spoken.push(line.text); },
    cancel: () => { window.__cancelled += 1; },
  };
  Object.defineProperty(window, "speechSynthesis", { configurable: true, get: () => synth });

  window.SpeechRecognition = function () {
    this.lang = "";
    this.continuous = false;
    this.interimResults = false;
    this.onresult = null;
    this.onerror = null;
    this.onend = null;
    window.__rec = this;
  };
  window.SpeechRecognition.prototype.start = function () { window.__recStarts += 1; };
  window.SpeechRecognition.prototype.stop = function () {
    if (typeof this.onend === "function") this.onend();
  };
  window.__say = (text, isFinal) => {
    const rec = window.__rec;
    if (!rec || typeof rec.onresult !== "function") return;
    const result = [{ transcript: text }];
    result.isFinal = Boolean(isFinal);
    rec.onresult({ resultIndex: 0, results: [result] });
  };
  navigator.mediaDevices.getUserMedia = () => {
    const ctx = new AudioContext();
    const osc = ctx.createOscillator();
    osc.frequency.value = 220;
    const dest = ctx.createMediaStreamDestination();
    osc.connect(dest);
    osc.start();
    window.__micTracks = dest.stream.getTracks();
    return Promise.resolve(dest.stream);
  };
}
"""

#: Ni reconnaissance vocale ni micro : le repli doit parler français et garder le texte.
NO_ENGINE = """
() => {
  Object.defineProperty(window, "SpeechRecognition", { configurable: true, value: undefined });
  Object.defineProperty(window, "webkitSpeechRecognition", { configurable: true, value: undefined });
  navigator.mediaDevices.getUserMedia = () => Promise.reject(
    Object.assign(new Error("refusé"), { name: "NotAllowedError" })
  );
}
"""


def _frames(*tokens: str) -> str:
    body = "event: open\ndata: {}\n\n"
    for token in tokens:
        body += "event: token\ndata: " + json.dumps({"text": token}) + "\n\n"
    body += "event: done\ndata: {}\n\n"
    return body


def open_voice_app(browser, server, engine: str | None = FAKE_ENGINE):
    context = browser.new_context()
    if engine:
        # `add_init_script` évalue la chaîne telle quelle : il faut APPELER la fonction.
        context.add_init_script(f"({engine})();")
    page = context.new_page()
    page.goto(server.url, wait_until="domcontentloaded")
    page.wait_for_selector("#input", timeout=30000)
    page.wait_for_timeout(1500)
    return context, page


def display(page, selector: str) -> str:
    return page.eval_on_selector(selector, "el => getComputedStyle(el).display")


def start_listening(page, *, allow: bool = True) -> None:
    """Clique Parler et répond au consentement s'il s'affiche (premier usage)."""
    page.click("#voice-talk")
    if page.locator("#voice-consent").is_visible():
        page.click("#voice-consent-allow" if allow else "#voice-consent-deny")


def painted_pixels(page, selector: str) -> int:
    return page.eval_on_selector(
        selector,
        """canvas => {
            const ctx = canvas.getContext('2d');
            const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
            let count = 0;
            for (let i = 3; i < data.length; i += 4) {
                if (data[i] > 8) count += 1;
            }
            return count;
        }""",
    )


def test_the_cockpit_opens_as_a_modal_and_paints_the_wave(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        assert display(page, MODAL) == "none", "le cockpit ne s'ouvre pas tout seul"
        assert display(page, "#voice-backdrop") == "none"
        assert page.locator("#voice-open").is_visible(), (
            "le bouton d'ouverture vit dans le composer"
        )
        entry = page.eval_on_selector("#voice-open", "el => el.getBoundingClientRect().toJSON()")
        assert entry["width"] > 0 and entry["height"] > 0

        page.click("#voice-open")
        assert display(page, MODAL) == "flex"
        assert display(page, "#voice-backdrop") != "none", "le fond doit assombrir la page"
        box = page.eval_on_selector(MODAL, "el => el.getBoundingClientRect().toJSON()")
        viewport = page.viewport_size or {"width": 1280, "height": 720}
        assert box["width"] >= 560 and box["width"] <= viewport["width"]
        assert page.get_attribute(MODAL, "role") == "dialog"
        assert page.get_attribute(MODAL, "aria-modal") == "true"

        page.wait_for_function(
            "() => { const c = document.getElementById('voice-canvas');"
            " return c && c.width > 0 && c.height > 0; }",
            timeout=5000,
        )
        page.wait_for_timeout(300)
        assert painted_pixels(page, "#voice-canvas") > 200, "la bulle doit être dessinée"

        page.click("#voice-close")
        assert display(page, MODAL) == "none"
        assert display(page, "#voice-backdrop") == "none"
    finally:
        context.close()


def test_the_two_visual_modes_switch(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        assert page.get_attribute("#voice-canvas", "data-mode") == "bubble"
        page.click("#voice-mode-curve")
        assert page.get_attribute("#voice-canvas", "data-mode") == "curve"
        assert page.get_attribute("#voice-mode-curve", "aria-selected") == "true"
        assert page.get_attribute("#voice-mode-bubble", "aria-selected") == "false"
        page.wait_for_timeout(200)
        assert painted_pixels(page, "#voice-canvas") > 100, "la courbe doit être dessinée"
        page.click("#voice-mode-bubble")
        assert page.get_attribute("#voice-canvas", "data-mode") == "bubble"
        assert page.get_attribute("#voice-mode-bubble", "aria-selected") == "true"
    finally:
        context.close()


def test_fullscreen_shows_the_wave_and_the_live_thread(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Bonjour ", "depuis UH."),
        ),
    )
    try:
        page.click("#voice-open")
        page.click("#voice-fullscreen")
        assert page.get_attribute("#voice-fullscreen", "aria-pressed") == "true"
        box = page.eval_on_selector(MODAL, "el => el.getBoundingClientRect().toJSON()")
        viewport = page.viewport_size or {"width": 1280, "height": 720}
        assert abs(box["width"] - viewport["width"]) <= 2, f"largeur {box['width']}"
        assert abs(box["height"] - viewport["height"]) <= 2, f"hauteur {box['height']}"
        assert abs(box["x"]) <= 2 and abs(box["y"]) <= 2
        thread = page.eval_on_selector("#voice-thread", "el => el.getBoundingClientRect().toJSON()")
        assert thread["height"] >= 60, f"le fil doit rester visible en plein écran {thread}"
        canvas = page.eval_on_selector("#voice-canvas", "el => el.getBoundingClientRect().toJSON()")
        assert canvas["height"] >= 120, f"la vague doit rester grande {canvas}"

        page.fill("#input", "bonjour")
        page.press("#input", "Enter")
        expect(page.locator("#voice-thread .voice-msg-user").last).to_contain_text(
            "bonjour", timeout=15000
        )
        expect(page.locator("#voice-thread .voice-msg-assistant").last).to_contain_text(
            "Bonjour depuis UH.", timeout=15000
        )
        assert page.inner_text("#voice-thread").strip(), "le fil de discussion est lisible"
    finally:
        context.close()


def test_escape_reduces_fullscreen_then_closes(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.click("#voice-fullscreen")
        page.keyboard.press("Escape")
        assert "voice-full" not in (page.get_attribute(MODAL, "class") or "")
        assert display(page, MODAL) == "flex", "Échap réduit d'abord le plein écran"
        page.keyboard.press("Escape")
        assert display(page, MODAL) == "none", "un second Échap ferme la modale"
    finally:
        context.close()


def test_a_final_phrase_is_sent_without_pressing_enter(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Reçu cinq sur cinq."),
        ),
    )
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)

        page.evaluate("() => window.__say('bonjour UH', false)")
        expect(page.locator("#voice-preview")).to_have_text("bonjour UH", timeout=5000)

        page.evaluate("() => window.__say('bonjour UH', true)")
        expect(page.locator("#messages .msg.user").last).to_contain_text(
            "bonjour UH", timeout=15000
        )
        expect(page.locator("#voice-thread .voice-msg-assistant").last).to_contain_text(
            "Reçu cinq sur cinq.", timeout=15000
        )
        assert page.locator("#voice-preview").is_hidden(), "la prévisualisation se vide après envoi"
    finally:
        context.close()


def test_send_now_sends_the_interim_phrase_manually(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Bien reçu."),
        ),
    )
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
        page.evaluate("() => window.__say('phrase gardée', false)")
        expect(page.locator("#voice-preview")).to_have_text("phrase gardée", timeout=5000)
        assert not page.locator("#voice-send").is_disabled(), "Envoyer maintenant s'active"
        page.click("#voice-send")
        expect(page.locator("#messages .msg.user").last).to_contain_text(
            "phrase gardée", timeout=15000
        )
    finally:
        context.close()


def test_stop_cuts_the_ai_voice(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Première phrase de la réponse. Deuxième phrase."),
        ),
    )
    try:
        page.click("#voice-open")
        assert page.get_attribute("#voice-tts", "aria-checked") == "true", (
            "voix de l'IA active par défaut"
        )
        page.fill("#input", "raconte")
        page.press("#input", "Enter")
        page.wait_for_function("() => window.__spoken.length >= 1", timeout=15000)
        page.click("#voice-stop")
        page.wait_for_function("() => window.__cancelled >= 1", timeout=5000)
        spoken_before = page.evaluate("() => window.__spoken.length")
        page.wait_for_timeout(300)
        assert page.evaluate("() => window.__spoken.length") == spoken_before
    finally:
        context.close()


def test_to_mute_tts_switches_it_off_and_persists(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.click("#voice-tts")
        assert page.get_attribute("#voice-tts", "aria-checked") == "false"
        assert page.evaluate("() => localStorage.getItem('uh.voicecockpit.tts')") == "0"
        page.click("#voice-tts")
        assert page.get_attribute("#voice-tts", "aria-checked") == "true"
    finally:
        context.close()


def test_the_subtitle_can_be_hidden_for_a_pure_bubble(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        assert page.get_attribute("#voice-caption-toggle", "aria-checked") == "true"
        page.click("#voice-caption-toggle")
        stage = page.eval_on_selector(".voice-stage", "el => el.className")
        assert "voice-no-sub" in stage
        assert display(page, "#voice-caption") == "none"
        assert display(page, "#voice-preview") == "none"
    finally:
        context.close()


def test_without_speech_recognition_the_modal_speaks_french_and_text_still_works(
    browser, server
) -> None:
    context, page = open_voice_app(browser, server, engine=NO_ENGINE)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Le texte passe."),
        ),
    )
    try:
        page.click("#voice-open")
        start_listening(page)
        status = page.locator("#voice-status")
        expect(status).to_be_visible(timeout=5000)
        expect(status).to_contain_text("reconnaissance vocale n'est pas disponible")
        expect(status).to_contain_text("chat texte reste utilisable")

        # Le chat texte continue de fonctionner dans la même page.
        page.fill("#input", "à la main")
        page.press("#input", "Enter")
        expect(page.locator("#messages .msg.assistant").last).to_contain_text(
            "Le texte passe.", timeout=15000
        )
    finally:
        context.close()


def test_a_refused_microphone_says_so_without_breaking_the_chat(browser, server) -> None:
    engine = """
    () => {
      window.SpeechRecognition = function () {
        this.onresult = null; this.onerror = null; this.onend = null;
      };
      window.SpeechRecognition.prototype.start = function () {
        setTimeout(() => {
          if (typeof this.onerror === "function") this.onerror({ error: "not-allowed" });
        }, 20);
      };
      window.SpeechRecognition.prototype.stop = function () {};
      navigator.mediaDevices.getUserMedia = () => Promise.reject(
        Object.assign(new Error("refusé"), { name: "NotAllowedError" })
      );
    }
    """
    context, page = open_voice_app(browser, server, engine=engine)
    try:
        page.click("#voice-open")
        start_listening(page)
        status = page.locator("#voice-status")
        expect(status).to_be_visible(timeout=5000)
        expect(status).to_contain_text("Micro refusé")
        assert page.locator("#input").is_editable(), "le chat texte reste utilisable"
    finally:
        context.close()


def test_first_use_asks_consent_before_the_browser_can_send_voice(browser, server) -> None:
    """Chrome/Edge envoient l'audio du micro à Google/Microsoft : accord explicite d'abord."""
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.click("#voice-talk")
        panel = page.locator("#voice-consent")
        expect(panel).to_be_visible(timeout=5000)
        expect(panel).to_contain_text("Google ou de Microsoft")
        expect(panel).to_contain_text("UH ne peut pas l'en empêcher")
        assert page.evaluate("() => window.__recStarts") == 0, "rien ne démarre avant l'accord"

        page.click("#voice-consent-deny")
        expect(panel).to_be_hidden()
        expect(page.locator("#voice-status")).to_contain_text("Reconnaissance refusée")
        assert page.evaluate("() => window.__recStarts") == 0, "refuser ne démarre rien"
        assert page.locator("#input").is_editable(), "le chat texte reste utilisable"
    finally:
        context.close()


def test_allowing_consent_starts_listening_and_is_remembered(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
        expect(page.locator("#voice-consent")).to_be_hidden()
        assert page.evaluate("() => localStorage.getItem('uh.voicecockpit.stt-consent')") == "1"

        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_timeout(1500)
        page.click("#voice-open")
        page.click("#voice-talk")
        expect(page.locator("#voice-consent")).to_be_hidden()
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
    finally:
        context.close()


def test_local_only_lock_cuts_the_browser_recognition(browser, make_server) -> None:
    """UH_ALLOW_REMOTE=0 : la voix ne peut pas partir chez Google/Microsoft."""
    server = make_server("home-voice-local-lock", extra_env={"UH_ALLOW_REMOTE": "0"})
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Le texte passe."),
        ),
    )
    try:
        page.click("#voice-open")
        talk = page.locator("#voice-talk")
        expect(talk).to_be_disabled(timeout=5000)
        status = page.locator("#voice-status")
        expect(status).to_be_visible(timeout=5000)
        expect(status).to_contain_text("local-only")
        expect(status).to_contain_text("Google")
        # Même forcé en JavaScript, le verrou gagne : rien ne démarre.
        page.evaluate("() => document.getElementById('voice-talk').click()")
        page.wait_for_timeout(300)
        assert page.evaluate("() => window.__recStarts") == 0
        expect(page.locator("#voice-consent")).to_be_hidden()

        page.fill("#input", "à la main")
        page.press("#input", "Enter")
        expect(page.locator("#messages .msg.assistant").last).to_contain_text(
            "Le texte passe.", timeout=15000
        )
    finally:
        context.close()


def test_voice_send_keeps_the_draft_in_the_composer(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Reçu."),
        ),
    )
    try:
        page.click("#voice-open")
        page.fill("#input", "brouillon à garder")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
        page.evaluate("() => window.__say('phrase vocale', true)")
        expect(page.locator("#messages .msg.user").last).to_contain_text(
            "phrase vocale", timeout=15000
        )
        expect(page.locator("#input")).to_have_value("brouillon à garder")
        assert page.input_value("#input") == "brouillon à garder", "le brouillon n'est pas écrasé"
    finally:
        context.close()


def test_a_repeated_final_phrase_is_sent_only_once(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    page.route(
        "**/api/sessions/*/chat",
        lambda route: route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=_frames("Une seule réponse."),
        ),
    )
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
        page.evaluate(
            "() => { window.__say('une seule fois', true); window.__say('une seule fois', true); }"
        )
        expect(page.locator("#messages .msg.user").last).to_contain_text(
            "une seule fois", timeout=15000
        )
        page.wait_for_timeout(700)
        assert page.locator("#messages .msg.user").count() == 1, "aucun double envoi automatique"
    finally:
        context.close()


def test_stop_and_close_cut_the_microphone_stream(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function(
            "() => window.__micTracks && window.__micTracks[0]"
            " && window.__micTracks[0].readyState === 'live'",
            timeout=8000,
        )
        page.click("#voice-stop")
        page.wait_for_function(
            "() => window.__micTracks.every(t => t.readyState === 'ended')", timeout=5000
        )

        start_listening(page)
        page.wait_for_function(
            "() => window.__micTracks && window.__micTracks[0]"
            " && window.__micTracks[0].readyState === 'live'",
            timeout=8000,
        )
        page.click("#voice-close")
        page.wait_for_function(
            "() => window.__micTracks.every(t => t.readyState === 'ended')", timeout=5000
        )
    finally:
        context.close()


def test_talk_is_disabled_until_the_status_answers(browser, server) -> None:
    """Fail-closed : avant /api/status, Parler est grisé — pas de fenêtre sous verrou."""
    context = browser.new_context()
    context.add_init_script(f"({FAKE_ENGINE})();")
    page = context.new_page()
    held: list = []
    page.route("**/api/status*", lambda route: held.append(route))
    try:
        page.goto(server.url, wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_timeout(400)
        page.click("#voice-open")
        talk = page.locator("#voice-talk")
        expect(talk).to_be_disabled(timeout=3000)
        expect(page.locator("#voice-status")).to_contain_text("Vérification du mode local")
        page.evaluate("() => document.getElementById('voice-talk').click()")
        page.wait_for_timeout(200)
        assert page.evaluate("() => window.__recStarts") == 0, "aucun démarrage avant la réponse"
        assert len(held) == 1, "la requête /api/status est bien retenue"

        # Le serveur répond « verrouillé » : le bouton reste grisé, l'explication change.
        held[0].fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(
                {
                    "version": "0.0.0-test",
                    "provider": "",
                    "model": "",
                    "terminal": False,
                    "remote_locked": True,
                    "install": {},
                }
            ),
        )
        expect(page.locator("#voice-status")).to_contain_text("local-only", timeout=5000)
        expect(talk).to_be_disabled()
        assert page.evaluate("() => window.__recStarts") == 0
    finally:
        context.close()


def test_withdrawing_consent_stops_listening_and_asks_again(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
        reset = page.locator("#voice-consent-reset")
        expect(reset).to_be_visible(timeout=5000)
        expect(reset).to_contain_text("Retirer mon accord")

        page.click("#voice-consent-reset")
        expect(reset).to_be_hidden()
        assert page.evaluate("() => localStorage.getItem('uh.voicecockpit.stt-consent')") == "0"
        expect(page.locator("#voice-status")).to_contain_text("Accord retiré")
        page.wait_for_function(
            "() => !window.__micTracks || window.__micTracks.every(t => t.readyState === 'ended')",
            timeout=5000,
        )
        starts_before = page.evaluate("() => window.__recStarts")
        page.click("#voice-talk")
        expect(page.locator("#voice-consent")).to_be_visible(timeout=5000)
        assert page.evaluate("() => window.__recStarts") == starts_before, (
            "sans nouvel accord, rien ne redémarre"
        )
        page.click("#voice-consent-allow")
        page.wait_for_function(f"() => window.__recStarts > {starts_before}", timeout=5000)
    finally:
        context.close()
