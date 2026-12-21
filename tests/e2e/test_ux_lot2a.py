"""Lot UX 2A : densité et mise en page (indépendant de l'environnement).

Les états du bandeau de configuration et du badge de confidentialité sont forcés par
les routes `/api/setup`, `/api/providers` et `/api/router/settings` : les mesures ne
dépendent ni de `#mic`, ni d'OmniRoute, ni du `HOME` de la machine, et restent vraies
sur un runner CI vierge.
"""

from __future__ import annotations

import json
import re

import pytest

pytestmark = pytest.mark.e2e

BOOT_ENDPOINTS = ("/api/providers", "/api/models", "/api/setup")

LOCAL_ROWS = [
    {
        "name": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "local": True,
        "model": "lfm3",
        "keys": 0,
        "verified": "custom",
        "custom": True,
        "in_chain": True,
    },
]
REMOTE_ROWS = [
    *LOCAL_ROWS,
    {
        "name": "deepseek",
        "base_url": "https://api.deepseek.com",
        "local": False,
        "model": "deepseek-flash",
        "keys": 1,
        "verified": "partial",
        "custom": False,
        "in_chain": True,
    },
]
KEYS = {
    "cloudflare": {"configured": False, "source": "none", "account_id": "", "key_hints": []},
    "deepseek": {"configured": False, "key_hints": []},
    "omniroute": {"detected": False, "base_url": "", "has_key": False, "config_path": ""},
}
SETTINGS = {
    "allow_remote": False,
    "allow_remote_fallback": False,
    "consent": False,
    "consent_date": "",
    "strategy": "priority",
    "extra_providers": "",
    "warning": "consentement requis",
}
LONG_MODEL = {
    "choices": [
        {"id": "auto/best-free", "provider": "omnirouter", "local": False, "note": ""},
    ],
    "current": {"id": "auto/best-free", "provider": "omnirouter"},
    "model": "auto/best-free",
    "provider": "omnirouter",
    "ollama": [],
}


def _json_route(page, pattern: str, body: dict) -> None:
    page.route(
        re.compile(pattern),
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(body)
        ),
    )


def _open_app(
    browser,
    server,
    *,
    width: int,
    height: int,
    setup_needed: bool,
    remote: bool = False,
    models: dict | None = None,
):
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    _json_route(
        page,
        r".*/api/setup$",
        {"needed": setup_needed, "huggingface_models": []},
    )
    if models is not None:
        _json_route(page, r".*/api/models$", models)
    if remote is not None:
        _json_route(
            page,
            r".*/api/providers$",
            {
                "providers": REMOTE_ROWS if remote else LOCAL_ROWS,
                "key_entry_allowed": True,
                "keys": KEYS,
            },
        )
        _json_route(page, r".*/api/router/settings$", SETTINGS)
    seen: set[str] = set()
    page.on(
        "response",
        lambda response: [
            seen.add(endpoint) for endpoint in BOOT_ENDPOINTS if endpoint in response.url
        ],
    )
    page.goto(server.url, wait_until="domcontentloaded")
    page.wait_for_selector("#input", timeout=30000)
    page.wait_for_selector("#splash", state="hidden", timeout=30000)
    deadline = 0
    while not set(BOOT_ENDPOINTS).issubset(seen) and deadline < 30000:
        page.wait_for_timeout(100)
        deadline += 100
    if setup_needed:
        page.wait_for_function(
            "() => { const b = document.getElementById('setup-banner');"
            " return Boolean(b) && !b.hidden && b.textContent.trim().length > 0; }",
            timeout=20000,
        )
    else:
        page.wait_for_timeout(400)
    return context, page


MEASURE = """() => {
  const q = (selector) => document.querySelector(selector);
  const R = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
    return {x:+r.x.toFixed(2), y:+r.y.toFixed(2), w:+r.width.toFixed(2), h:+r.height.toFixed(2),
      top:+r.top.toFixed(2), bottom:+r.bottom.toFixed(2), left:+r.left.toFixed(2),
      right:+r.right.toFixed(2), sw: el.scrollWidth, cw: el.clientWidth,
      sh: el.scrollHeight, ch: el.clientHeight}; };
  const visible = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const rowsOf = (els) => {
    const ys = [];
    for (const el of els) {
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      const y = r.y + r.height / 2;
      if (!ys.some((v) => Math.abs(v - y) < 6)) ys.push(y);
    }
    return ys.length;
  };
  const topbar = q('.topbar');
  const topbarItems = topbar
    ? [
        ...topbar.querySelectorAll(
          ':scope > *, .topbar-extra > *, .topbar-status > *'
        ),
      ].filter(
        (el) =>
          !el.classList.contains('topbar-extra') &&
          !el.classList.contains('topbar-status') &&
          visible(el)
      )
    : [];
  const banner = q('#setup-banner');
  const chips = q('#command-chips');
  const cockpit = q('#voice-cockpit');
  const more = q('.topbar-more-btn');
  const attentionStyle = more ? getComputedStyle(more, '::after') : null;
  const stop = q('#stop');
  const model = (() => {
    const select = q('#model-select');
    if (!select) return null;
    const option = select.selectedOptions[0];
    const text = option ? option.textContent : '';
    const style = getComputedStyle(select);
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const rect = select.getBoundingClientRect();
    return {
      text,
      value: select.value,
      title: select.title,
      width: +rect.width.toFixed(2),
      textWidth: +context.measureText(text).width.toFixed(2),
    };
  })();
  const topbarControls = topbar
    ? [...topbar.querySelectorAll('button, select')].filter(visible)
    : [];
  return {
    vw: innerWidth, vh: innerHeight,
    topbar: R(topbar),
    topbarRows: rowsOf(topbarItems),
    model,
    topbarControls: topbarControls.map((el) => ({id: el.id, ...R(el)})),
    moreOpen: Boolean(topbar && topbar.classList.contains('more-open')),
    attention: more
      ? {
          active: more.classList.contains('has-attention'),
          content: attentionStyle.content,
          width: attentionStyle.width,
          height: attentionStyle.height,
          background: attentionStyle.backgroundColor,
        }
      : null,
    stop: {...R(stop), disabled: stop?.disabled, hidden: stop?.hidden},
    modeFont: q('#mode-badge') ? getComputedStyle(q('#mode-badge')).fontSize : '',
    privacy: {...R(q('#privacy-badge')), hidden: q('#privacy-badge')?.hidden,
      state: q('#privacy-badge')?.dataset.state || '',
      text: (q('#privacy-badge')?.textContent || '').slice(0, 160)},
    banner: {...R(banner), hidden: banner?.hidden,
      fontSize: banner ? getComputedStyle(banner).fontSize : '',
      buttonFonts: banner
        ? [...banner.querySelectorAll('button')].map(
            (el) => getComputedStyle(el).fontSize
          )
        : [],
      buttonRows: banner ? rowsOf([...banner.querySelectorAll('button')]) : 0,
      buttons: banner ? [...banner.querySelectorAll('button')].map(R) : []},
    chips: {...R(chips), rows: rowsOf(chips ? [...chips.children] : []),
      overflowX: chips ? getComputedStyle(chips).overflowX : ''},
    voice: {...R(cockpit), hidden: cockpit?.hidden,
      docked: cockpit?.classList.contains('voice-docked') || false},
    messages: R(q('#messages')),
    composer: R(q('#composer')),
    input: R(q('#input')),
    layout: R(q('#layout')),
    panel: R(q('#providers-panel')),
    doc: R(document.documentElement),
  };
}"""


def _measure(page) -> dict:
    return page.evaluate(MEASURE)


@pytest.mark.parametrize(
    "width,height",
    [(390, 844), (360, 740), (320, 568)],
    ids=["390x844", "360x740", "320x568"],
)
def test_mobile_topbar_stays_within_two_rows_and_130px(browser, server, width, height) -> None:
    context, page = _open_app(browser, server, width=width, height=height, setup_needed=False)
    try:
        geom = _measure(page)
        assert geom["topbarRows"] <= 2, f"topbar {width} px : {geom['topbarRows']} rangées"
        assert geom["topbar"]["h"] <= 130, f"topbar {width} px : {geom['topbar']['h']} px > 130 px"
    finally:
        context.close()


def test_mobile_menu_keeps_secondary_controls_reachable_at_44px(browser, server) -> None:
    """Les contrôles secondaires sont atteignables via ⋯ et mesurent ≥ 44 px."""
    context, page = _open_app(browser, server, width=390, height=844, setup_needed=False)
    try:
        expected = (
            "#menu-toggle",
            "#mode-badge",
            "#panel-toggle",
            "#model-select",
            "#model-advanced",
            "#role-select",
            "#data-open",
            "#dreams-open",
        )
        for selector in expected:
            assert page.locator(selector).count() == 1, f"{selector} retiré du DOM"
        assert page.locator("#stop").count() == 1, "#stop retiré du DOM"
        assert page.locator("#stop").is_hidden(), (
            "Arrêter désactivé reste replié ; il doit sortir du menu dès qu'il est activé"
        )
        page.click(".topbar-more-btn")
        page.wait_for_function(
            "() => document.querySelector('.topbar')?.classList.contains('more-open')",
            timeout=5000,
        )
        geom = _measure(page)
        visible_ids = {item["id"] for item in geom["topbarControls"] if item["w"] > 1}
        for selector in expected:
            assert selector[1:] in visible_ids, f"{selector} n'est pas atteignable sur mobile"
        for item in geom["topbarControls"]:
            assert item["h"] >= 44 - 0.5, f"cible tactile trop basse : {item}"
            assert item["w"] >= 44 - 0.5, f"cible tactile trop étroite : {item}"
        # Le badge de confidentialité reste visible quand le menu est ouvert.
        privacy = geom["privacy"]
        assert not privacy["hidden"] and privacy["h"] > 0
        assert privacy["right"] <= geom["vw"] + 0.5
    finally:
        context.close()


@pytest.mark.parametrize(
    "width,height",
    [(390, 844), (360, 740), (320, 568)],
    ids=["390x844", "360x740", "320x568"],
)
def test_mobile_stop_is_visible_without_opening_the_menu_when_enabled(
    browser, server, width, height
) -> None:
    context, page = _open_app(browser, server, width=width, height=height, setup_needed=False)
    try:
        page.evaluate("() => { document.getElementById('stop').disabled = false; }")
        page.wait_for_function(
            "() => { const s = document.getElementById('stop');"
            " return Boolean(s) && !s.disabled && getComputedStyle(s).display !== 'none'; }",
            timeout=5000,
        )
        geom = _measure(page)
        stop = geom["stop"]
        assert geom["moreOpen"] is False, "Arrêter ne doit pas exiger l'ouverture du menu"
        assert geom["topbarRows"] <= 2, f"topbar {width} px : {geom['topbarRows']} rangées"
        assert geom["topbar"]["h"] <= 130, f"topbar {width} px : {geom['topbar']['h']} px > 130 px"
        assert stop["w"] >= 44 - 0.5 and stop["h"] >= 44 - 0.5, stop
        assert stop["left"] >= -0.5 and stop["right"] <= geom["vw"] + 0.5, stop
        assert stop["top"] >= geom["topbar"]["top"] - 0.5, stop
        assert stop["bottom"] <= geom["topbar"]["bottom"] + 0.5, stop
        privacy = geom["privacy"]
        assert not privacy["hidden"] and privacy["h"] > 0 and privacy["w"] > 0
        assert privacy["right"] <= geom["vw"] + 0.5, privacy
        assert privacy["sw"] <= privacy["cw"] + 1, (
            f"badge rogné : {privacy['sw']} > {privacy['cw']}"
        )
        assert privacy["sh"] <= privacy["ch"] + 1, f"badge tronqué : {privacy}"
    finally:
        context.close()


@pytest.mark.parametrize("state", ["view-stale", "model-note"])
def test_mobile_topbar_state_raises_attention_without_opening_the_menu(
    browser, server, state
) -> None:
    context, page = _open_app(browser, server, width=390, height=844, setup_needed=False)
    try:
        assert _measure(page)["attention"]["active"] is False
        page.evaluate(
            """(state) => {
              const node = document.getElementById(state);
              if (state === 'model-note') node.textContent = 'non enregistré';
              node.hidden = false;
            }""",
            state,
        )
        page.wait_for_function(
            "() => document.querySelector('.topbar-more-btn')?.classList.contains('has-attention')",
            timeout=5000,
        )
        geom = _measure(page)
        assert geom["moreOpen"] is False, "la pastille doit se voir sans ouvrir le menu"
        attention = geom["attention"]
        assert attention["active"] is True
        assert attention["content"] not in ("none", "normal"), attention
        assert attention["width"] not in ("0px", "auto"), attention
        assert attention["background"] not in ("rgba(0, 0, 0, 0)", "transparent"), attention
        page.click(".topbar-more-btn")
        page.wait_for_selector(f"#{state}", state="visible", timeout=5000)
        if state == "view-stale":
            assert page.inner_text("#view-stale") == "Actualiser la vue"
        else:
            assert "non enregistré" in page.inner_text("#model-note")
        page.evaluate(
            "(state) => { document.getElementById(state).hidden = true; }",
            state,
        )
        page.wait_for_function(
            "() => !document.querySelector('.topbar-more-btn')?.classList.contains('has-attention')",
            timeout=5000,
        )
    finally:
        context.close()


@pytest.mark.parametrize(
    "width,height",
    [(390, 844), (360, 740), (320, 568)],
    ids=["390x844", "360x740", "320x568"],
)
def test_mobile_mode_and_setup_texts_are_at_least_12px(browser, server, width, height) -> None:
    context, page = _open_app(browser, server, width=width, height=height, setup_needed=True)
    try:
        page.wait_for_selector("#setup-banner button", timeout=10000)
        geom = _measure(page)
        assert float(geom["modeFont"].removesuffix("px")) >= 12, geom["modeFont"]
        assert float(geom["banner"]["fontSize"].removesuffix("px")) >= 12, geom["banner"]
        button_fonts = geom["banner"]["buttonFonts"]
        assert button_fonts, "boutons du bandeau absents"
        assert all(float(size.removesuffix("px")) >= 12 for size in button_fonts), button_fonts
        assert geom["banner"]["buttonRows"] == 1, geom["banner"]
        assert geom["banner"]["h"] <= 110, geom["banner"]
        assert geom["topbarRows"] <= 2, geom["topbarRows"]
        assert geom["topbar"]["h"] <= 130, geom["topbar"]
    finally:
        context.close()


@pytest.mark.parametrize("remote", [False, True], ids=["local", "remote"])
@pytest.mark.parametrize(
    "width,height",
    [(390, 844), (360, 740), (320, 568)],
    ids=["390x844", "360x740", "320x568"],
)
def test_privacy_badge_is_visible_and_unclipped_in_both_states(
    browser, server, remote, width, height
) -> None:
    context, page = _open_app(
        browser, server, width=width, height=height, setup_needed=False, remote=remote
    )
    try:
        page.wait_for_selector("#privacy-badge:not([hidden])", timeout=20000)
        geom = _measure(page)
        badge = geom["privacy"]
        expected = "ce tour peut sortir de la machine" if remote else "100 % local"
        assert expected in badge["text"], f"état du badge inattendu : {badge['text']}"
        assert not badge["hidden"] and badge["h"] > 0 and badge["w"] > 0
        assert badge["left"] >= -0.5 and badge["right"] <= geom["vw"] + 0.5, badge
        assert badge["sw"] <= badge["cw"] + 1, f"badge rogné : {badge['sw']} > {badge['cw']}"
        assert badge["sh"] <= badge["ch"] + 1, f"badge tronqué en hauteur : {badge}"
    finally:
        context.close()


@pytest.mark.parametrize(
    "width,height",
    [(390, 844), (360, 740), (320, 568)],
    ids=["390x844", "360x740", "320x568"],
)
def test_mobile_setup_banner_has_one_button_row_and_is_at_most_110px(
    browser, server, width, height
) -> None:
    context, page = _open_app(browser, server, width=width, height=height, setup_needed=True)
    try:
        page.wait_for_selector("#setup-banner button", timeout=10000)
        geom = _measure(page)
        banner = geom["banner"]
        assert not banner["hidden"] and banner["h"] > 0
        assert banner["buttonRows"] == 1, (
            f"bandeau {width} px : {banner['buttonRows']} rangée(s) de boutons"
        )
        assert banner["h"] <= 110, f"bandeau {width} px : {banner['h']} px > 110 px"
        assert banner["right"] <= geom["vw"] + 0.5, banner
        for button in banner["buttons"]:
            assert button["left"] >= -0.5 and button["right"] <= geom["vw"] + 0.5, button
            assert button["h"] >= 44 - 0.5, f"bouton du bandeau trop bas : {button}"
    finally:
        context.close()


@pytest.mark.parametrize(
    "width,height",
    [(390, 844), (360, 740), (320, 568)],
    ids=["390x844", "360x740", "320x568"],
)
def test_mobile_command_chips_are_a_single_scrolling_row_at_most_36px(
    browser, server, width, height
) -> None:
    context, page = _open_app(browser, server, width=width, height=height, setup_needed=False)
    try:
        geom = _measure(page)
        chips = geom["chips"]
        assert chips["rows"] == 1, f"puces {width} px : {chips['rows']} rangées"
        assert chips["h"] <= 36, f"puces {width} px : {chips['h']} px > 36 px"
        assert chips["overflowX"] in ("auto", "scroll"), chips["overflowX"]
    finally:
        context.close()


def test_mobile_voice_dock_is_at_most_150px(browser, server) -> None:
    context, page = _open_app(browser, server, width=390, height=844, setup_needed=True)
    try:
        page.click("#voice-open")
        page.click("#voice-dock")
        page.wait_for_function(
            "() => document.querySelector('#voice-cockpit')?.classList.contains('voice-docked')",
            timeout=5000,
        )
        geom = _measure(page)
        assert geom["voice"]["docked"] is True
        assert geom["voice"]["h"] <= 150, f"cockpit ancré mobile : {geom['voice']['h']} px > 150 px"
        assert geom["composer"]["bottom"] <= geom["vh"] + 1
    finally:
        context.close()


def test_mobile_transcript_heights_at_390x844(browser, server) -> None:
    context, page = _open_app(browser, server, width=390, height=844, setup_needed=True)
    try:
        with_banner = _measure(page)["messages"]["h"]
        assert with_banner >= 380, f"#messages avec bandeau : {with_banner} px < 380 px"
        page.click("#voice-open")
        page.click("#voice-dock")
        page.wait_for_function(
            "() => document.querySelector('#voice-cockpit')?.classList.contains('voice-docked')",
            timeout=5000,
        )
        with_dock = _measure(page)["messages"]["h"]
        assert with_dock >= 220, f"#messages bandeau + dock : {with_dock} px < 220 px"
    finally:
        context.close()
    context, page = _open_app(browser, server, width=390, height=844, setup_needed=False)
    try:
        clean = _measure(page)["messages"]["h"]
        assert clean >= 420, f"#messages sans bandeau ni dock : {clean} px < 420 px"
    finally:
        context.close()


@pytest.mark.parametrize("setup_needed", [False, True], ids=["sans_bandeau", "avec_bandeau"])
def test_320x568_composer_stays_inside_the_viewport(browser, server, setup_needed) -> None:
    context, page = _open_app(browser, server, width=320, height=568, setup_needed=setup_needed)
    try:
        geom = _measure(page)
        assert geom["composer"]["bottom"] <= 568 + 1, (
            f"composer hors fenêtre (bandeau={setup_needed}) : {geom['composer']}"
        )
        assert geom["input"]["h"] >= 44 and geom["input"]["w"] >= 320 - 32 - 1
        assert geom["layout"]["sw"] <= geom["layout"]["cw"] + 1
    finally:
        context.close()


def test_desktop_1280_topbar_is_two_rows_and_at_most_100px_with_panel_open(browser, server) -> None:
    context, page = _open_app(browser, server, width=1280, height=800, setup_needed=False)
    try:
        classes = page.get_attribute("#layout", "class") or ""
        assert "right-collapsed" not in classes, "panneau ouvert attendu sur desktop"
        geom = _measure(page)
        assert geom["topbarRows"] <= 2, f"topbar desktop : {geom['topbarRows']} rangées"
        assert geom["topbar"]["h"] <= 100, f"topbar desktop : {geom['topbar']['h']} px > 100 px"
        visible_ids = {item["id"] for item in geom["topbarControls"]}
        for required in ("mode-badge", "model-select", "role-select", "data-open", "stop"):
            assert required in visible_ids, f"contrôle desktop retiré : {required}"
    finally:
        context.close()


def test_desktop_1280_long_model_name_is_identifiable(browser, server) -> None:
    context, page = _open_app(
        browser,
        server,
        width=1280,
        height=800,
        setup_needed=False,
        models=LONG_MODEL,
    )
    try:
        page.wait_for_function(
            "() => document.querySelectorAll('#model-select option').length > 0",
            timeout=20000,
        )
        page.wait_for_timeout(200)
        classes = page.get_attribute("#layout", "class") or ""
        assert "right-collapsed" not in classes, "panneau ouvert attendu sur desktop"
        geom = _measure(page)
        model = geom["model"]
        assert "auto/best-free" in model["text"] and "OmniRoute" in model["text"], model
        assert geom["topbarRows"] <= 2, f"topbar desktop : {geom['topbarRows']} rangées"
        assert geom["topbar"]["h"] <= 100, f"topbar desktop : {geom['topbar']['h']} px > 100 px"
        assert model["width"] > 150, f"sélecteur resté figé à 150 px : {model}"
        assert model["width"] <= 250 + 0.5, f"sélecteur au-delà du maximum : {model}"
        assert model["width"] >= model["textWidth"] + 32, (
            f"texte du modèle tronqué : {model['textWidth']} px pour {model['width']} px"
        )
    finally:
        context.close()
