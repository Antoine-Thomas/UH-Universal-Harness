"""Mode ancré du cockpit vocal : un bandeau dans le flux, pas une surcouche.

Ce que ces tests prouvent par la page elle-même :
- l'état ancré change le rôle (`region`, plus de `aria-modal`), retire le voile et se
  place AU-DESSUS du composer sans recouvrir `#input`, `#send`, la colonne de droite
  ni la zone des messages (espace réservé, pas surcouche) ; à 1280 px comme à 390 px
  aucun bouton du bandeau n'est coupé ;
- le canvas se redimensionne après la bascule (la courbe n'est ni étirée ni figée) ;
- ancré et plein écran ne sont jamais actifs ensemble ;
- la dictée et le brouillon du composer cohabitent, et le micro n'est pas coupé par
  la bascule ; un micro débranché est annoncé et arrête l'écoute ;
- Échap ne ferme rien en ancré (la croix seule ferme) ; la préférence est mémorisée.

    pytest -o addopts="" -m e2e tests/e2e/test_voice_dock.py -q
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

MODAL = "#voice-cockpit"

#: Doubles de la plateforme, identiques à test_voice_cockpit : synthèse inerte,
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


def _frames(*tokens: str) -> str:
    body = "event: open\ndata: {}\n\n"
    for token in tokens:
        body += "event: token\ndata: " + json.dumps({"text": token}) + "\n\n"
    body += "event: done\ndata: {}\n\n"
    return body


def open_voice_app(browser, server, *, width: int = 1280, height: int = 800):
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_init_script(f"({FAKE_ENGINE})();")
    page = context.new_page()
    page.goto(server.url, wait_until="domcontentloaded")
    page.wait_for_selector("#input", timeout=30000)
    page.wait_for_timeout(1500)
    return context, page


def box(page, selector: str) -> dict:
    return page.eval_on_selector(selector, "el => el.getBoundingClientRect().toJSON()")


def display(page, selector: str) -> str:
    return page.eval_on_selector(selector, "el => getComputedStyle(el).display")


def classes(page) -> str:
    return page.get_attribute(MODAL, "class") or ""


def start_listening(page) -> None:
    page.click("#voice-talk")
    if page.locator("#voice-consent").is_visible():
        page.click("#voice-consent-allow")


def overlaps(a: dict, b: dict) -> bool:
    return not (
        a["right"] <= b["left"] + 1
        or b["right"] <= a["left"] + 1
        or a["bottom"] <= b["top"] + 1
        or b["bottom"] <= a["top"] + 1
    )


@pytest.mark.parametrize(
    "viewport",
    [{"width": 1280, "height": 800}, {"width": 390, "height": 844}],
    ids=["1280", "390"],
)
def test_dock_reserves_space_above_the_composer_without_covering_it(browser, server, viewport):
    context, page = open_voice_app(
        browser, server, width=viewport["width"], height=viewport["height"]
    )
    try:
        page.click("#voice-open")
        assert page.get_attribute(MODAL, "role") == "dialog"
        page.click("#voice-dock")

        assert "voice-docked" in classes(page), "la bascule ajoute la classe du bandeau"
        assert page.get_attribute(MODAL, "role") == "region"
        assert page.get_attribute(MODAL, "aria-modal") is None, "un bandeau n'est pas modal"
        assert display(page, "#voice-backdrop") == "none", "aucun voile en ancré"
        assert page.get_attribute("#voice-open", "aria-haspopup") is None, (
            "un bandeau n'est plus un dialogue"
        )
        assert page.get_attribute("#voice-dock", "aria-pressed") == "true"

        cockpit = box(page, MODAL)
        composer = box(page, "#composer")
        messages = box(page, "#messages")
        assert cockpit["height"] > 0 and cockpit["width"] > 0
        assert cockpit["bottom"] <= composer["top"] + 2, (
            f"le bandeau doit être AU-DESSUS du composer {cockpit} vs {composer}"
        )
        assert composer["top"] >= cockpit["bottom"] - 2
        assert messages["height"] > 0, "la zone des messages garde de la place"

        for selector in ("#composer", "#input", "#send"):
            assert not overlaps(cockpit, box(page, selector)), (
                f"{selector} ne doit jamais être recouvert par le bandeau"
            )
        right_display = display(page, ".rightbar")
        if right_display != "none":
            right = box(page, ".rightbar")
            if right["width"] > 0:
                assert not overlaps(cockpit, right), "la colonne de droite reste libre"

        # Aucun bouton du bandeau n'est coupé, à 1280 comme à 390 px.
        geometry = page.eval_on_selector(
            MODAL,
            """host => {
                const rect = host.getBoundingClientRect();
                const buttons = [...host.querySelectorAll('.voice-head-actions button, .voice-controls button')];
                return {
                    scrollWidth: host.scrollWidth,
                    clientWidth: host.clientWidth,
                    buttons: buttons.map(b => {
                        const r = b.getBoundingClientRect();
                        const style = getComputedStyle(b);
                        return {
                            id: b.id,
                            top: r.top, bottom: r.bottom, left: r.left, right: r.right,
                            width: r.width, height: r.height,
                            shown: style.display !== 'none' && !b.hidden,
                        };
                    }),
                    host: {top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right},
                };
            }""",
        )
        assert geometry["scrollWidth"] <= geometry["clientWidth"] + 1, "pas de débordement"
        shown = [b for b in geometry["buttons"] if b["shown"]]
        assert shown, "les boutons du bandeau existent"
        for item in shown:
            assert item["width"] > 0 and item["height"] > 0, f"bouton invisible {item}"
            assert item["top"] >= geometry["host"]["top"] - 1, f"coupé en haut: {item}"
            assert item["bottom"] <= geometry["host"]["bottom"] + 1, (
                f"bouton tronqué en bas du bandeau: {item}"
            )
            assert item["left"] >= geometry["host"]["left"] - 1, f"coupé à gauche: {item}"
            assert item["right"] <= geometry["host"]["right"] + 1, f"coupé à droite: {item}"
    finally:
        context.close()


def test_the_canvas_resizes_after_docking(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.wait_for_function(
            "() => { const c = document.getElementById('voice-canvas');"
            " return c && c.width > 0 && c.height > 0; }",
            timeout=5000,
        )

        def metrics() -> dict:
            return page.eval_on_selector(
                "#voice-canvas",
                """c => {
                    const dpr = Math.min(2, window.devicePixelRatio || 1);
                    return {
                        clientWidth: c.clientWidth,
                        clientHeight: c.clientHeight,
                        width: c.width,
                        height: c.height,
                        dpr,
                    };
                }""",
            )

        before = metrics()
        assert before["clientWidth"] > 0 and before["clientHeight"] > 0
        assert before["width"] == round(before["clientWidth"] * before["dpr"])
        assert before["height"] == round(before["clientHeight"] * before["dpr"])

        page.click("#voice-dock")
        page.wait_for_timeout(400)
        after = metrics()
        assert after["clientWidth"] > 0 and after["clientHeight"] > 0
        assert after["clientWidth"] != before["clientWidth"], "la largeur du canvas change"
        assert after["height"] == round(after["clientHeight"] * after["dpr"]), (
            f"le canvas est réajusté à la zone du bandeau: {after}"
        )
        assert after["width"] == round(after["clientWidth"] * after["dpr"]), (
            f"le canvas est réajusté à la zone du bandeau: {after}"
        )
        assert after["clientHeight"] < before["clientHeight"], "le bandeau est plus court"

        painted = page.eval_on_selector(
            "#voice-canvas",
            """canvas => {
                const ctx = canvas.getContext('2d');
                const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
                let count = 0;
                for (let i = 3; i < data.length; i += 4) if (data[i] > 8) count += 1;
                return count;
            }""",
        )
        assert painted > 100, "la vague continue d'être dessinée dans le bandeau"
    finally:
        context.close()


def test_docked_and_fullscreen_are_mutually_exclusive(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.click("#voice-dock")
        assert "voice-docked" in classes(page) and "voice-full" not in classes(page)

        page.click("#voice-fullscreen")
        assert "voice-full" in classes(page), "le plein écran s'active"
        assert "voice-docked" not in classes(page), "le plein écran quitte l'ancrage"
        assert page.get_attribute(MODAL, "role") == "dialog"
        assert page.get_attribute(MODAL, "aria-modal") == "true"
        assert display(page, "#voice-backdrop") != "none"
        assert page.evaluate("() => document.body.classList.contains('modal-open')")

        page.click("#voice-dock")
        assert "voice-docked" in classes(page), "l'ancrage reprend la main"
        assert "voice-full" not in classes(page)
        assert page.get_attribute(MODAL, "role") == "region"
        assert page.get_attribute(MODAL, "aria-modal") is None
        assert display(page, "#voice-backdrop") == "none"
        assert not page.evaluate("() => document.body.classList.contains('modal-open')")
    finally:
        context.close()


def test_dictation_and_draft_coexist_while_docked(browser, server) -> None:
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
        page.click("#voice-dock")
        page.fill("#input", "brouillon à garder")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)

        page.evaluate("() => window.__say('bonjour bandeau', true)")
        expect(page.locator("#messages .msg.user").last).to_contain_text(
            "bonjour bandeau", timeout=15000
        )
        expect(page.locator("#input")).to_have_value("brouillon à garder")
        assert page.input_value("#input") == "brouillon à garder", "le brouillon n'est pas écrasé"

        # Le champ texte reste utilisable pendant la dictée : taper ne réveille rien.
        page.click("#input")
        page.keyboard.type(" + ajout")
        assert page.input_value("#input") == "brouillon à garder + ajout"
    finally:
        context.close()


def test_the_microphone_stream_survives_the_dock_toggle(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__recStarts >= 1", timeout=5000)
        page.wait_for_function("() => window.__micTracks && window.__micTracks.length > 0")
        assert page.evaluate("() => window.__micTracks[0].readyState") == "live"

        page.click("#voice-dock")
        page.click("#voice-dock")
        page.wait_for_timeout(200)
        assert page.evaluate("() => window.__micTracks[0].readyState") == "live", (
            "la bascule ne coupe pas le micro"
        )
        assert page.evaluate("() => window.__recStarts") == 1, "aucun redémarrage de l'écoute"
        assert page.get_attribute("#voice-talk", "aria-pressed") == "true"
    finally:
        context.close()


def test_a_finished_microphone_track_is_announced_and_stops_the_capture(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        start_listening(page)
        page.wait_for_function("() => window.__micTracks && window.__micTracks.length > 0")
        page.evaluate("() => window.__micTracks[0].dispatchEvent(new Event('ended'))")
        expect(page.locator("#voice-status")).to_contain_text("Micro débranché", timeout=5000)
        assert page.get_attribute("#voice-talk", "aria-pressed") == "false"
    finally:
        context.close()


def test_escape_leaves_the_docked_bandeau_open_and_the_cross_closes_it(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.click("#voice-dock")
        page.keyboard.press("Escape")
        assert display(page, MODAL) == "flex", "Échap ne ferme rien en ancré"
        assert "voice-docked" in classes(page)

        page.click("#voice-close")
        assert display(page, MODAL) == "none"
        assert display(page, "#voice-backdrop") == "none"
        assert not page.evaluate("() => document.body.classList.contains('modal-open')")
    finally:
        context.close()


def test_the_docked_preference_is_remembered(browser, server) -> None:
    context, page = open_voice_app(browser, server)
    try:
        page.click("#voice-open")
        page.click("#voice-dock")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_timeout(1500)

        page.click("#voice-open")
        assert "voice-docked" in classes(page), "la préférence est relue"
        assert page.get_attribute(MODAL, "role") == "region"
        assert display(page, "#voice-backdrop") == "none"
        assert page.get_attribute("#voice-dock", "aria-pressed") == "true"
    finally:
        context.close()
