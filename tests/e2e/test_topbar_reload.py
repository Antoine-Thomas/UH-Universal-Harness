"""U1 in a real browser: reload from the header without losing the conversation.

The session and its messages live in SQLite; the header button is only a page
reload. This test seeds a stored conversation, clicks the button, and checks
that the same session is active again with both messages restored.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import expect

from .conftest import Server, open_app

pytestmark = pytest.mark.e2e

USER_TEXT = "bonjour avant rechargement"
ASSISTANT_TEXT = "réponse conservée après rechargement"


def seed(home: Path) -> None:
    from uh.store import Store

    store = Store(home / "uh.db")
    try:
        session = store.create_session(title="preuve bouton recharger")
        store.append_message(session, {"role": "user", "content": USER_TEXT})
        store.append_message(session, {"role": "assistant", "content": ASSISTANT_TEXT})
    finally:
        store.close()


def test_the_topbar_reload_button_keeps_the_session_and_messages(browser, make_server) -> None:
    server: Server = make_server("home-topbar-reload", seed=seed)
    context, page = open_app(browser, server)
    try:
        expect(page.locator("#reload-page")).to_be_visible(timeout=20000)
        expect(page.locator("#reload-page")).to_have_text("Recharger la page")
        expect(page.locator("#reload-page")).to_have_attribute("aria-label", "Recharger la page")
        expect(page.locator(".msg.user .content")).to_have_text(USER_TEXT, timeout=20000)
        expect(page.locator(".msg.assistant .content")).to_have_text(ASSISTANT_TEXT, timeout=20000)
        active = page.locator(".session-list li.session.active")
        expect(active).to_have_count(1, timeout=20000)
        before = active.get_attribute("data-id")
        assert before, "the seeded session must be the active one"

        with page.expect_navigation(wait_until="domcontentloaded"):
            page.click("#reload-page")

        expect(page.locator("#input")).to_be_visible(timeout=30000)
        expect(page.locator(".msg.user .content")).to_have_text(USER_TEXT, timeout=20000)
        expect(page.locator(".msg.assistant .content")).to_have_text(ASSISTANT_TEXT, timeout=20000)
        expect(page.locator(".session-list li.session.active")).to_have_attribute(
            "data-id", before, timeout=20000
        )
    finally:
        context.close()
