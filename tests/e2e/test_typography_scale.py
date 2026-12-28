"""Typographie du cockpit : échelle, trois tailles, clavier, thèmes et zoom 200 %."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402


def _open_decision(page) -> None:
    if not page.locator("#providers-panel").is_visible():
        for selector in ("#panel-toggle", "#providers-open"):
            if page.locator(selector).is_visible():
                page.click(selector)
                page.wait_for_timeout(200)
                break
    if page.eval_on_selector("#providers-panel", "el => el.classList.contains('collapsed')"):
        page.click("#providers-open")
        page.wait_for_timeout(200)
    page.click("#group-decision")
    page.wait_for_timeout(500)
    if not page.locator("#decision-view .text-size-field").is_visible():
        page.click("#tab-decision")
        page.wait_for_timeout(150)
    page.wait_for_selector("#decision-view .text-size-field", timeout=20000)


def _font_size(page, selector: str) -> float:
    return float(page.eval_on_selector(selector, "el => parseFloat(getComputedStyle(el).fontSize)"))


def test_the_text_size_control_has_three_accessible_choices(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        _open_decision(page)
        fieldset = page.locator("#decision-view .text-size-field")
        assert fieldset.is_visible()
        legend = fieldset.locator("legend")
        assert legend.evaluate("el => el.textContent.trim()") == "Taille du texte"
        radios = fieldset.locator('input[name="uh-text-size"]')
        assert radios.count() == 3
        for value, label in (
            ("standard", "Standard"),
            ("large", "Grand"),
            ("xlarge", "Très grand"),
        ):
            radio = page.get_by_role("radio", name=label, exact=True)
            assert radio.count() == 1
            assert radio.get_attribute("value") == value
        assert page.locator('input[name="uh-text-size"][value="standard"]').is_checked()
        assert page.evaluate("document.documentElement.dataset.textSize") == "standard"
    finally:
        context.close()


def test_three_sizes_scale_decision_approval_and_error_surfaces(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        _open_decision(page)
        page.evaluate(
            """() => {
                const host = document.querySelector('#decision-panel');
                for (const [tag, cls, text] of [
                    ['p', 'decision-headline', 'Décision'],
                    ['p', 'decision-note', 'Note de décision'],
                    ['div', 'approval-card', 'Approbation'],
                    ['p', 'warning', 'Erreur'],
                    ['div', 'error-detail', 'Détail'],
                ]) {
                    const node = document.createElement(tag);
                    node.className = cls;
                    node.id = `scale-${cls}`;
                    node.textContent = text;
                    host.appendChild(node);
                }
            }"""
        )
        selectors = (
            "#scale-decision-headline",
            "#scale-decision-note",
            "#scale-approval-card",
            "#scale-warning",
            "#scale-error-detail",
        )
        page.check('input[name="uh-text-size"][value="standard"]')
        standard = {selector: _font_size(page, selector) for selector in selectors}
        page.check('input[name="uh-text-size"][value="large"]')
        large = {selector: _font_size(page, selector) for selector in selectors}
        page.check('input[name="uh-text-size"][value="xlarge"]')
        xlarge = {selector: _font_size(page, selector) for selector in selectors}
        for selector in selectors:
            assert standard[selector] < large[selector] < xlarge[selector], selector
            assert xlarge[selector] == pytest.approx(standard[selector] * 1.25, rel=0.01)
    finally:
        context.close()


def test_the_size_choice_persists_across_reload_and_keyboard_navigation(browser, server) -> None:
    context, page = open_app(browser, server)
    try:
        _open_decision(page)
        standard = page.get_by_role("radio", name="Standard", exact=True)
        standard.focus()
        page.keyboard.press("ArrowRight")
        assert page.get_by_role("radio", name="Grand", exact=True).is_checked()
        assert page.evaluate("document.documentElement.dataset.textSize") == "large"
        page.keyboard.press("ArrowRight")
        assert page.get_by_role("radio", name="Très grand", exact=True).is_checked()
        assert page.evaluate("document.documentElement.dataset.textSize") == "xlarge"
        assert page.evaluate("localStorage.getItem('uh.text.size.v1')") == "xlarge"

        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        page.wait_for_timeout(1200)
        assert page.evaluate("document.documentElement.dataset.textSize") == "xlarge"
        assert page.locator('input[name="uh-text-size"][value="xlarge"]').is_checked()
    finally:
        context.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_text_size_at_200_percent_zoom_in_both_themes(browser, server, theme: str) -> None:
    context, page = open_app(browser, server)
    try:
        page.set_viewport_size({"width": 1440, "height": 1000})
        _open_decision(page)
        page.evaluate("() => { document.documentElement.style.zoom = '200%'; }")
        page.evaluate("theme => { document.documentElement.dataset.theme = theme; }", theme)
        page.get_by_role("radio", name="Très grand", exact=True).check()
        assert page.evaluate("document.documentElement.dataset.theme") == theme
        assert page.evaluate("document.documentElement.dataset.textSize") == "xlarge"
        fieldset = page.locator("#decision-view .text-size-field")
        assert fieldset.is_visible()
        assert _font_size(page, "#decision-view .text-size-field legend") == pytest.approx(13.75)
        box = fieldset.bounding_box()
        assert box is not None and box["width"] > 0 and box["height"] > 0
    finally:
        context.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize(
    ("viewport", "width", "height"), [("mobile", 640, 900), ("desktop", 1280, 800)]
)
def test_warning_banners_and_mode_card_hints_scale_in_both_layouts(
    browser, server, theme: str, viewport: str, width: int, height: int
) -> None:
    context, page = open_app(browser, server)
    try:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate(
            """theme => {
                document.documentElement.dataset.theme = theme;
                document.body.insertAdjacentHTML(
                    'beforeend',
                    '<div id="scale-warning" class="warning">Alerte</div>' +
                    '<div class="mode-card" id="scale-mode-card">' +
                    '<div id="scale-mode-hint" class="panel-hint">Instructions du mode</div>' +
                    '</div>'
                );
            }""",
            theme,
        )
        mobile = viewport == "mobile"
        warning_standard = 13.0 if mobile else 12.0
        hint_standard = 11.0
        expected = {
            "standard": (warning_standard, hint_standard),
            "large": (warning_standard * 1.125, hint_standard * 1.125),
            "xlarge": (warning_standard * 1.25, hint_standard * 1.25),
        }
        for value, (warning_size, hint_size) in expected.items():
            page.evaluate(
                """size => {
                    const radio = document.querySelector(
                        `input[name="uh-text-size"][value="${size}"]`
                    );
                    radio.checked = true;
                    radio.dispatchEvent(new Event("change", { bubbles: true }));
                }""",
                value,
            )
            assert page.evaluate("document.documentElement.dataset.textSize") == value
            assert _font_size(page, "#scale-warning") == pytest.approx(warning_size, rel=0.01)
            assert _font_size(page, "#scale-mode-hint") == pytest.approx(hint_size, rel=0.01)
            assert page.evaluate("document.documentElement.dataset.theme") == theme
    finally:
        context.close()
