"""G48 — la galerie d'un résultat d'outil vit dans le message, pas dans la carte.

Mesure du 01/12 (C2, C5) : une recherche d'images d'un tour de chat dessinait sa
galerie **dans la carte d'outil** — un bloc séparé, après la bulle de réponse,
replié au rechargement. Le JSON du résultat reste la vérité technique ; l'image
doit être lisible.

Ces tests passent par le vrai chemin de rechargement : une session **stockée**
(comme après F5), rendue par `renderHistory`, puis le DOM réel de Chromium. Ils
échouent si la galerie n'est plus raccordée au message.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

from .conftest import Server, open_app  # noqa: E402

PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
    "hKmMIQAAAABJRU5ErkJggg=="
)
PNG_URL = f"data:image/png;base64,{PNG}"

IMAGES = [
    {
        "title": "Chien dans une péniche",
        "thumb": "https://thumb.example/1.jpg",
        "page": "https://example.org/1",
        "licence": "by-sa 4.0",
        "author": "Alice",
        "domain": "example.org",
        "provider": "flickr",
    },
    {
        "title": "Berger australien",
        "thumb": "https://thumb.example/2.jpg",
        "page": "https://example.org/2",
        "licence": "cc0",
        "author": "Bob",
        "domain": "example.org",
        "provider": "openverse",
    },
    {
        "title": "Chiot",
        "thumb": "https://thumb.example/3.jpg",
        "page": "https://example.org/3",
        "licence": "by 2.0",
        "author": "Carol",
        "domain": "example.org",
        "provider": "openverse",
    },
    {
        "title": "Traîneau",
        "thumb": "https://thumb.example/4.jpg",
        "page": "https://example.org/4",
        "licence": "by-sa 4.0",
        "author": "Dan",
        "domain": "example.org",
        "provider": "flickr",
    },
]


def payload(results: list[dict], query: str = "chien") -> dict:
    return {"query": query, "results": results, "count": len(results), "engine": "openverse"}


def seed_tool(home: Path, name: str, content: dict) -> None:
    """Une session telle que la base la garde après un tour d'outil."""
    from uh.store import Store

    store = Store(home / "uh.db")
    try:
        session = store.create_session(title="preuve G48")
        store.append_message(session, {"role": "user", "content": "des photos de chien"})
        store.append_message(
            session,
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps({"query": "chien"})},
                    }
                ],
            },
        )
        store.append_message(
            session,
            {
                "role": "tool",
                "name": name,
                "tool_call_id": "call_1",
                "content": json.dumps(content),
            },
        )
        store.append_message(session, {"role": "assistant", "content": "voici"})
    finally:
        store.close()


def seed_search(home: Path, results: list[dict]) -> None:
    seed_tool(home, "web_image_search", payload(results))


def open_seeded(browser, make_server, seed) -> tuple:
    server: Server = make_server(seed=seed)
    context, page = open_app(browser, server)
    return context, page


def figures(page):
    return page.locator(".msg.assistant .gallery figure.gallery-item")


def test_four_images_are_in_the_message_not_in_the_card(browser, make_server) -> None:
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, IMAGES))
    try:
        expect(figures(page)).to_have_count(4, timeout=20000)
        expect(page.locator(".tool-card .gallery")).to_have_count(0)
        card = page.locator("details.tool-card").first
        assert card.evaluate("el => el.open") is False, "la carte doit rester repliée"
        first = figures(page).first.locator("img.gallery-img")
        assert (first.get_attribute("src") or "").startswith("/api/media/thumb?")
    finally:
        context.close()


def test_one_image_is_in_the_message(browser, make_server) -> None:
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, IMAGES[:1]))
    try:
        expect(figures(page)).to_have_count(1, timeout=20000)
        expect(figures(page).first.locator(".card-licence")).to_have_text(
            "licence : by-sa 4.0 — auteur : Alice"
        )
    finally:
        context.close()


def test_no_image_draws_nothing(browser, make_server) -> None:
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, []))
    try:
        expect(page.locator("details.tool-card").first).to_be_attached(timeout=20000)
        expect(page.locator(".gallery")).to_have_count(0)
    finally:
        context.close()


def test_an_invalid_thumb_is_never_drawn(browser, make_server) -> None:
    """Une vignette absente n'est pas une image : aucune figure, aucune requête."""
    broken = [dict(IMAGES[0], thumb="")]
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, broken))
    seen: list[str] = []
    page.on("request", lambda request: seen.append(request.url))
    try:
        expect(page.locator("details.tool-card").first).to_be_attached(timeout=20000)
        page.wait_for_timeout(800)
        assert page.locator(".gallery").count() == 0
        assert not [url for url in seen if "/api/media/thumb" in url], seen
    finally:
        context.close()


def test_a_thumb_that_is_not_a_url_stays_inside_the_proxy(browser, make_server) -> None:
    """Une chaîne invalide part au proxy de UH, jamais chez un tiers, et finit unavailable."""
    odd = [dict(IMAGES[0], thumb="pas-une-url")]
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, odd))
    seen: list[str] = []
    page.on("request", lambda request: seen.append(request.url))
    page.route("**/api/media/thumb*", lambda route: route.fulfill(status=415, body=""))
    try:
        figure = figures(page).first
        expect(figure).to_have_class("gallery-item unavailable", timeout=20000)
        assert all("/api/media/thumb" in url for url in seen if "pas-une-url" in url), seen
    finally:
        context.close()


def test_a_refused_thumb_is_visibly_unavailable(browser, make_server) -> None:
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, IMAGES[:1]))
    page.route("**/api/media/thumb*", lambda route: route.fulfill(status=415, body=""))
    try:
        figure = figures(page).first
        expect(figure).to_have_class("gallery-item unavailable", timeout=20000)
    finally:
        context.close()


def test_provenance_is_shown_only_when_it_exists(browser, make_server) -> None:
    unknown = [{"title": "Sans métadonnées", "thumb": "https://thumb.example/5.jpg", "page": ""}]
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, unknown))
    try:
        expect(figures(page)).to_have_count(1, timeout=20000)
        expect(figures(page).first.locator(".card-licence")).to_have_text(
            "licence : inconnue — auteur : inconnu"
        )
    finally:
        context.close()


def test_the_gallery_comes_before_the_card(browser, make_server) -> None:
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, IMAGES[:2]))
    try:
        expect(figures(page)).to_have_count(2, timeout=20000)
        order = page.evaluate(
            """() => {
                const rows = Array.from(document.querySelectorAll("#messages > *"));
                const gallery = document.querySelector(".msg.assistant .gallery");
                const card = document.querySelector("details.tool-card");
                const host = gallery && gallery.closest(".msg");
                return [rows.indexOf(host), rows.indexOf(card)];
            }"""
        )
        assert order[0] != -1 and order[1] != -1, order
        assert order[0] < order[1], f"galerie apres la carte : {order}"
    finally:
        context.close()


def test_the_gallery_survives_a_reload(browser, make_server) -> None:
    context, page = open_seeded(browser, make_server, lambda home: seed_search(home, IMAGES))
    try:
        expect(figures(page)).to_have_count(4, timeout=20000)
        page.reload()
        expect(figures(page)).to_have_count(4, timeout=20000)
        expect(page.locator(".tool-card .gallery")).to_have_count(0)
        expect(figures(page).first.locator(".card-licence")).to_have_text(
            "licence : by-sa 4.0 — auteur : Alice"
        )
    finally:
        context.close()


def test_execute_code_artifacts_keep_their_own_render(browser, make_server) -> None:
    """G47 non-régression : une image d'`execute_code` reste un artefact, sans licence."""

    def seed(home: Path) -> None:
        from uh.store import Store

        store = Store(home / "uh.db")
        try:
            session = store.create_session(title="preuve G48 artefacts")
            store.append_message(session, {"role": "user", "content": "dessine"})
            store.append_message(
                session,
                {
                    "role": "assistant",
                    "content": "voici le dessin",
                    "artifacts": [
                        {"mime": "image/png", "bytes": 70, "data_url": PNG_URL, "note": "chien.png"}
                    ],
                },
            )
        finally:
            store.close()

    context, page = open_seeded(browser, make_server, seed)
    try:
        expect(page.locator(".msg.assistant .tool-artifact")).to_have_count(1, timeout=20000)
        assert page.locator(".card-licence").count() == 0, "aucune provenance inventée"
    finally:
        context.close()
