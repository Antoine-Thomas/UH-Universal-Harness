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
OLDER_TEXT = "message de la conversation ancienne"
RECENT_TEXT = "message de la conversation récente"


def seed(home: Path) -> None:
    from uh.store import Store

    store = Store(home / "uh.db")
    try:
        session = store.create_session(title="preuve bouton recharger")
        store.append_message(session, {"role": "user", "content": USER_TEXT})
        store.append_message(session, {"role": "assistant", "content": ASSISTANT_TEXT})
    finally:
        store.close()


def seed_two_sessions(home: Path) -> None:
    """Une session ancienne et une récente, la récente en tête de liste.

    Les horodatages sont forcés : deux créations dans la même seconde rendraient
    l'ordre ambigu, et le test doit savoir laquelle des deux est « la plus récente ».
    """
    import sqlite3

    from uh.store import Store

    store = Store(home / "uh.db")
    try:
        older = store.create_session(title="conversation ancienne")
        store.append_message(older, {"role": "user", "content": OLDER_TEXT})
        recent = store.create_session(title="conversation récente")
        store.append_message(recent, {"role": "user", "content": RECENT_TEXT})
    finally:
        store.close()
    with sqlite3.connect(home / "uh.db") as conn:
        conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?", ("2026-01-01T10:00:00+00:00", older)
        )
        conn.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?", ("2026-01-01T11:00:00+00:00", recent)
        )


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


def test_the_topbar_reload_button_keeps_an_older_session_that_was_selected(
    browser, make_server
) -> None:
    """Le rechargement revient à la conversation lue, pas à la plus récente.

    Deux sessions : la plus récente (celle que le boot ouvre) et une plus ancienne
    que l'utilisateur sélectionne. Sans mémoire de la session ouverte, le reload
    rouvrait la récente et la sélection était perdue.
    """
    server: Server = make_server("home-topbar-reload-older", seed=seed_two_sessions)
    context, page = open_app(browser, server)
    try:
        rows = page.locator(".session-list li.session")
        expect(rows).to_have_count(2, timeout=20000)
        active = page.locator(".session-list li.session.active")
        expect(active).to_have_count(1, timeout=20000)
        expect(active).to_contain_text("conversation récente", timeout=20000)

        older = page.locator(".session-list li.session", has_text="conversation ancienne")
        older_id = older.get_attribute("data-id")
        assert older_id, "la session ancienne doit porter son id dans la liste"
        assert older_id != active.get_attribute("data-id"), "deux sessions distinctes attendues"
        older.click()
        expect(active).to_have_attribute("data-id", older_id, timeout=20000)
        expect(page.locator(".msg.user .content")).to_have_text(OLDER_TEXT, timeout=20000)

        with page.expect_navigation(wait_until="domcontentloaded"):
            page.click("#reload-page")

        expect(page.locator("#input")).to_be_visible(timeout=30000)
        expect(page.locator(".session-list li.session.active")).to_have_attribute(
            "data-id", older_id, timeout=20000
        )
        expect(page.locator(".msg.user .content")).to_have_text(OLDER_TEXT, timeout=20000)
    finally:
        context.close()
