"""Lot UX 1 : panneau mobile au démarrage, boutons icône du composer, composer ≤ 768 px.

Trois défauts mesurés en phase 0 sur 320→390 px :
A. `loadProviders()` rouvrait le panneau replié après le boot (app.js).
B. `.composer button { padding: 0 18px }` rognait les boutons icône ; `#voice-open`
   n'avait pas d'icône dimensionnée et apparaissait comme une case vide.
C. à ≤ 768 px le composer débordait (input 26 px, Envoyer tronqué, page +2 px).
"""

from __future__ import annotations

import io

import pytest

pytestmark = pytest.mark.e2e

BOOT_ENDPOINTS = ("/api/providers", "/api/models", "/api/setup")


def _open_ux_app(browser, server, *, width: int, height: int):
    """Ouvrir l'app et attendre la fin réelle du boot (réponses + splash retiré)."""
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    seen: set[str] = set()

    def on_response(response) -> None:
        path = response.url.split("://", 1)[-1]
        path = "/" + path.split("/", 1)[-1] if "/" in path else path
        for endpoint in BOOT_ENDPOINTS:
            if response.url.endswith(endpoint) or endpoint in response.url:
                seen.add(endpoint)

    page.on("response", on_response)
    page.goto(server.url, wait_until="domcontentloaded")
    page.wait_for_selector("#input", timeout=30000)
    page.wait_for_selector("#splash", state="hidden", timeout=30000)
    page.wait_for_function(
        "() => { const l = document.querySelector('#layout'); return Boolean(l); }",
        timeout=30000,
    )
    deadline_ms = 0
    while not set(BOOT_ENDPOINTS).issubset(seen) and deadline_ms < 30000:
        page.wait_for_timeout(100)
        deadline_ms += 100
    assert set(BOOT_ENDPOINTS).issubset(seen), f"réponses de boot manquantes : {seen}"
    return context, page


def _panel_width(page) -> float:
    return float(
        page.eval_on_selector(
            "#providers-panel", "el => Math.round(el.getBoundingClientRect().width)"
        )
    )


def test_narrow_boot_keeps_the_configuration_panel_closed_then_opens_on_request(
    browser, server
) -> None:
    """A. À 390 px, le boot ne déplie pas le panneau ; une demande l'ouvre."""
    context, page = _open_ux_app(browser, server, width=390, height=844)
    try:
        # La règle du lot : encore replié 5 s après le démarrage complet.
        page.wait_for_timeout(5000)
        classes = page.get_attribute("#layout", "class") or ""
        assert "right-collapsed" in classes, "le boot a déplié le panneau sans clic"
        assert _panel_width(page) == 0, "la colonne Configuration mesure une largeur"

        # ⚙ de la topbar : ouverture demandée -> panneau visible et liste chargée.
        page.click("#panel-toggle")
        page.wait_for_function(
            "() => !document.querySelector('#layout').classList.contains('right-collapsed')",
            timeout=10000,
        )
        page.wait_for_function(
            "() => (document.querySelector('#providers-panel')?.innerText || '').includes('Fournisseurs')",
            timeout=20000,
        )
        assert _panel_width(page) > 0, "⚙ doit déplier le panneau"

        # Fermer, puis un rechargement complet (boot automatique) ne doit pas le rouvrir.
        page.click("#providers-close")
        page.wait_for_function(
            "() => document.querySelector('#layout').classList.contains('right-collapsed')",
            timeout=5000,
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_selector("#splash", state="hidden", timeout=30000)
        page.wait_for_function(
            "() => { const b = document.getElementById('setup-banner');"
            " return Boolean(b) && !b.hidden && b.innerText.includes('Configurer une IA'); }",
            timeout=20000,
        )
        page.wait_for_timeout(2000)
        classes = page.get_attribute("#layout", "class") or ""
        assert "right-collapsed" in classes, "un rechargement a rouvert le panneau"
        assert _panel_width(page) == 0

        # « Configurer une IA » (bandeau setup) : ouverture demandée, contenu visible.
        page.locator("#setup-banner button", has_text="Configurer une IA").click()
        page.wait_for_function(
            "() => !document.querySelector('#layout').classList.contains('right-collapsed')",
            timeout=10000,
        )
        page.wait_for_function(
            "() => document.querySelector('#local-view')?.hidden === false"
            " && (document.querySelector('#local-view')?.innerText || '').trim().length > 20",
            timeout=20000,
        )
        assert _panel_width(page) > 0, "« Configurer une IA » doit ouvrir le panneau"
    finally:
        context.close()


def _glyph_center(page, selector: str) -> dict:
    return page.eval_on_selector(
        selector,
        """el => {
            const btn = el.getBoundingClientRect();
            const svg = el.querySelector('svg');
            let glyph;
            if (svg) {
                glyph = svg.getBoundingClientRect();
            } else {
                const range = document.createRange();
                range.selectNodeContents(el);
                glyph = range.getBoundingClientRect();
            }
            return {
                button: {w: btn.width, h: btn.height, cx: btn.x + btn.width / 2, cy: btn.y + btn.height / 2},
                glyph: {w: glyph.width, h: glyph.height, cx: glyph.x + glyph.width / 2, cy: glyph.y + glyph.height / 2},
                dx: Math.abs((glyph.x + glyph.width / 2) - (btn.x + btn.width / 2)),
                dy: Math.abs((glyph.y + glyph.height / 2) - (btn.y + btn.height / 2)),
            };
        }""",
    )


def _inner_ink_pixels(page, selector: str) -> tuple[int, int]:
    """Compter les pixels du centre du bouton qui diffèrent du fond calculé."""
    from PIL import Image

    el = page.locator(selector)
    raw = el.screenshot()
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    bg = page.eval_on_selector(
        selector,
        "el => { const c = getComputedStyle(el).backgroundColor.match(/\\d+/g) || [0, 0, 0];"
        " return [Number(c[0]), Number(c[1]), Number(c[2])]; }",
    )
    w, h = image.size
    ink = 0
    total = 0
    for y in range(max(0, h // 5), min(h, h - h // 5)):
        for x in range(max(0, w // 5), min(w, w - w // 5)):
            r, g, b = image.getpixel((x, y))
            total += 1
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 60:
                ink += 1
    return ink, total


def test_composer_icon_buttons_are_centered_and_the_mic_wave_is_visible(browser, server) -> None:
    """B. Glyphes centrés à ±2 px, icône #voice-open 14–20 px, pixels hors fond."""
    context, page = _open_ux_app(browser, server, width=1280, height=800)
    try:
        page.wait_for_function(
            "() => { const b = document.getElementById('setup-banner');"
            " return Boolean(b) && !b.hidden; }",
            timeout=20000,
        )
        icons = []
        for selector in ("#attach", "#voice-open", "#mic", "#skill-open", "#llm-open"):
            if not page.locator(selector).is_visible():
                continue
            icons.append(selector)
            center = _glyph_center(page, selector)
            assert center["dx"] <= 2.0 and center["dy"] <= 2.0, (
                f"{selector} : glyphe décentré dx={center['dx']:.1f} dy={center['dy']:.1f}"
                f" ({center})"
            )
            assert center["button"]["w"] == 38 and center["button"]["h"] == 34, (
                f"{selector} : taille desktop changée {center['button']}"
            )
        assert "#attach" in icons and "#voice-open" in icons, icons
        desk = _composer_geometry(page)
        # Référence desktop : microphone visible seulement si un moteur de dictée
        # est installé (faster-whisper local, absent des runners CI). Sans #mic,
        # le champ récupère sa largeur (38 px) et un espacement (8 px) : 364,2 px,
        # puis 690,2 px panneau fermé. Les deux états sont des références exactes.
        mic_visible = page.locator("#mic").is_visible()
        open_input_w = 318.2 if mic_visible else 364.2
        closed_input_w = 644.2 if mic_visible else 690.2
        assert abs(desk["input"]["w"] - open_input_w) <= 1.0 and desk["input"]["h"] == 44, (
            f"champ desktop déplacé (mic={'visible' if mic_visible else 'absent'}) : {desk['input']}"
        )
        assert abs(desk["send"]["w"] - 90.6) <= 1.0 and desk["send"]["h"] == 34, (
            f"Envoyer desktop déplacé : {desk['send']}"
        )
        wave = page.eval_on_selector("#voice-open svg", "el => el.getBoundingClientRect().toJSON()")
        assert 14 <= wave["width"] <= 20 and 14 <= wave["height"] <= 20, (
            f"icône #voice-open hors dimensions : {wave}"
        )
        for theme in ("dark", "light"):
            page.evaluate("(theme) => { document.documentElement.dataset.theme = theme; }", theme)
            page.wait_for_timeout(100)
            ink, total = _inner_ink_pixels(page, "#voice-open")
            assert ink >= 8, (
                f"#voice-open n'a pas de pixels hors fond en thème {theme} : {ink}/{total}"
            )
        page.click("#providers-close")
        page.wait_for_function(
            "() => document.querySelector('#layout').classList.contains('right-collapsed')",
            timeout=5000,
        )
        closed = _composer_geometry(page)
        assert abs(closed["input"]["w"] - closed_input_w) <= 1.0 and closed["input"]["h"] == 44, (
            f"champ desktop panneau fermé déplacé (mic={'visible' if mic_visible else 'absent'}) : "
            f"{closed['input']}"
        )
        assert abs(closed["send"]["w"] - 90.6) <= 1.0 and closed["send"]["h"] == 34, (
            f"Envoyer desktop panneau fermé déplacé : {closed['send']}"
        )
    finally:
        context.close()


def _composer_geometry(page) -> dict:
    return page.evaluate(
        """() => {
            const R = (el) => { const r = el.getBoundingClientRect(); return {
                x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom }; };
            const composer = document.querySelector('#composer');
            const main = document.querySelector('main.main');
            const topbar = document.querySelector('.topbar');
            const input = document.querySelector('#input');
            const send = document.querySelector('#send');
            const visible = [...composer.querySelectorAll('button, textarea, input')]
                .filter(el => {
                    const c = getComputedStyle(el);
                    const r = el.getBoundingClientRect();
                    return c.display !== 'none' && c.visibility !== 'hidden' && r.width > 1 && r.height > 1;
                });
            return {
                vw: window.innerWidth, vh: window.innerHeight,
                docScrollW: document.documentElement.scrollWidth,
                docClientW: document.documentElement.clientWidth,
                mainScrollW: main.scrollWidth, mainClientW: main.clientWidth,
                bodyScrollW: document.body.scrollWidth, bodyClientW: document.body.clientWidth,
                composerScrollW: composer.scrollWidth, composerClientW: composer.clientWidth,
                topbar: R(topbar), input: R(input),
                inputScrollW: input.scrollWidth, inputClientW: input.clientWidth,
                send: R(send), sendScrollW: send.scrollWidth, sendClientW: send.clientWidth,
                controls: visible.map(el => ({id: el.id, tag: el.tagName, ...R(el)})),
                messages: R(document.querySelector('#messages')),
                docked: document.querySelector('#voice-cockpit')?.classList.contains('voice-docked') || false,
            };
        }"""
    )


@pytest.mark.parametrize(
    "viewport",
    [{"width": 390, "height": 844}, {"width": 360, "height": 740}, {"width": 320, "height": 568}],
    ids=["390x844", "360x740", "320x568"],
)
def test_narrow_composer_never_overflows_and_keeps_the_field_usable(
    browser, server, viewport: dict
) -> None:
    """C. ≤ 768 px : champ pleine largeur, Envoyer entier, aucun débordement."""
    context, page = _open_ux_app(
        browser, server, width=viewport["width"], height=viewport["height"]
    )
    try:
        page.wait_for_function(
            "() => { const b = document.getElementById('setup-banner');"
            " return Boolean(b) && !b.hidden && b.textContent.trim().length > 0; }",
            timeout=20000,
        )

        def check(label: str, geom: dict) -> None:
            vw = geom["vw"]
            assert geom["input"]["w"] >= vw - 32 - 1, (
                f"{label} : champ trop étroit {geom['input']['w']} pour {vw}"
            )
            assert geom["sendScrollW"] <= geom["sendClientW"] + 1, (
                f"{label} : Envoyer tronqué {geom['sendScrollW']} > {geom['sendClientW']}"
            )
            assert geom["docScrollW"] <= geom["docClientW"] + 1, (
                f"{label} : page déborde {geom['docScrollW']} > {geom['docClientW']}"
            )
            assert geom["mainScrollW"] <= geom["mainClientW"] + 1, (
                f"{label} : .main déborde {geom['mainScrollW']} > {geom['mainClientW']}"
            )
            assert geom["composerScrollW"] <= geom["composerClientW"] + 1, (
                f"{label} : composer déborde {geom['composerScrollW']} > {geom['composerClientW']}"
            )
            assert abs(geom["topbar"]["x"]) < 0.5, f"{label} : topbar.x={geom['topbar']['x']}"
            for control in geom["controls"]:
                assert control["x"] >= -0.5 and control["right"] <= vw + 0.5, (
                    f"{label} : {control['id'] or control['tag']} hors viewport {control}"
                )

        geom = _composer_geometry(page)
        check("nu", geom)

        # Dock vocal ouvert : le composer reste entièrement dans la fenêtre.
        page.click("#voice-open")
        page.wait_for_timeout(200)
        page.click("#voice-dock")
        page.wait_for_function(
            "() => document.querySelector('#voice-cockpit')?.classList.contains('voice-docked')",
            timeout=5000,
        )
        docked = _composer_geometry(page)
        assert docked["docked"] is True
        check("dock", docked)
    finally:
        context.close()
