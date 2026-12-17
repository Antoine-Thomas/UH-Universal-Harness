"""Le bandeau de confidentialité lit l'état réel et suit les changements.

Les deux états sont servis par les vraies routes `/api/providers` et
`/api/router/settings` (interceptées pour rendre les deux branches déterministes) :
- local pur : la phrase « 100 % local, 100 % privé » et la preuve locale s'affichent ;
- fournisseur distant configuré ou bascule autorisée : la promesse disparaît,
  remplacée par « ce tour peut sortir de la machine » et le nom du fournisseur.
Les mutations (changement des fournisseurs, enregistrement d'un réglage routeur)
rafraîchissent le bandeau.
"""

from __future__ import annotations

import json
import re

import pytest

pytestmark = pytest.mark.e2e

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
    {
        "name": "qwen-local",
        "base_url": "http://127.0.0.1:8000",
        "local": True,
        "model": "qwen",
        "keys": 1,
        "verified": "custom",
        "custom": True,
        "in_chain": True,
    },
    {
        "name": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "local": False,
        "model": "mistral-small-latest",
        "keys": 0,
        "verified": "partial",
        "custom": False,
        "in_chain": False,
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


def providers_body(rows: list[dict]) -> dict:
    return {"providers": rows, "key_entry_allowed": True, "keys": KEYS}


def settings_body(**overrides) -> dict:
    base = {
        "allow_remote": False,
        "allow_remote_fallback": False,
        "consent": False,
        "consent_date": "",
        "strategy": "priority",
        "extra_providers": "",
        "warning": "consentement requis",
    }
    base.update(overrides)
    return base


def install_routes(page, providers_state: dict, settings_state: dict) -> list[dict]:
    puts: list[dict] = []

    def providers_route(route) -> None:
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(providers_state["body"]),
        )

    def settings_route(route) -> None:
        if route.request.method == "PUT":
            sent = json.loads(route.request.post_data or "{}")
            puts.append(sent)
            settings_state["body"].update(settings_body(**sent))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(settings_state["body"]),
        )

    page.route(re.compile(r".*/api/providers$"), providers_route)
    page.route(re.compile(r".*/api/router/settings$"), settings_route)
    return puts


def open_page(browser, server):
    context = browser.new_context()
    page = context.new_page()
    return context, page


def wait_badge(page) -> str:
    page.wait_for_selector("#privacy-badge:not([hidden])", timeout=20000)
    return page.inner_text("#privacy-badge")


def test_local_only_state_shows_the_promise_and_its_local_proof(browser, server) -> None:
    providers_state = {"body": providers_body(LOCAL_ROWS)}
    settings_state = {"body": settings_body()}
    context, page = open_page(browser, server)
    install_routes(page, providers_state, settings_state)
    try:
        page.goto(server.url, wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        text = wait_badge(page)
        assert "100 % local, 100 % privé — vos données ne quittent jamais votre machine" in text
        assert "ollama" in text and "qwen-local" in text
        assert "ce tour peut sortir de la machine" not in text.lower()
    finally:
        context.close()


def test_a_configured_remote_provider_never_shows_the_local_promise(browser, server) -> None:
    providers_state = {"body": providers_body(REMOTE_ROWS)}
    settings_state = {"body": settings_body()}
    context, page = open_page(browser, server)
    install_routes(page, providers_state, settings_state)
    try:
        page.goto(server.url, wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        text = wait_badge(page)
        assert "ce tour peut sortir de la machine" in text.lower()
        assert "deepseek" in text
        assert "100 % local" not in text
    finally:
        context.close()


def test_the_fallback_switch_alone_never_shows_the_local_promise(browser, server) -> None:
    providers_state = {"body": providers_body(LOCAL_ROWS)}
    settings_state = {"body": settings_body(allow_remote_fallback=True)}
    context, page = open_page(browser, server)
    install_routes(page, providers_state, settings_state)
    try:
        page.goto(server.url, wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        text = wait_badge(page)
        assert "ce tour peut sortir de la machine" in text.lower()
        assert "100 % local" not in text
    finally:
        context.close()


def test_the_badge_refreshes_when_providers_change(browser, server) -> None:
    providers_state = {"body": providers_body(LOCAL_ROWS)}
    settings_state = {"body": settings_body()}
    context, page = open_page(browser, server)
    install_routes(page, providers_state, settings_state)
    try:
        page.goto(server.url, wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        assert "100 % local" in wait_badge(page)

        # Le badge est rendu avant la fin de loadProviders() (presets, rendus) :
        # sans attendre aria-busy=false, le clic rejoindrait la promesse en vol
        # et aucun GET /api/providers ne serait émis.
        page.wait_for_function(
            "() => document.getElementById('providers-panel')?.getAttribute('aria-busy') === 'false'",
            timeout=20000,
        )

        providers_state["body"] = providers_body(REMOTE_ROWS)
        # Le même geste utilisateur qu'un rechargement de la liste Fournisseurs.
        with page.expect_response(re.compile(r".*/api/providers$"), timeout=20000) as refreshed:
            page.locator("#tab-keys").click()
        assert refreshed.value.ok
        page.wait_for_function(
            "() => document.getElementById('privacy-badge').textContent"
            ".toLowerCase().includes('ce tour peut sortir de la machine')",
            timeout=20000,
        )
        text = page.inner_text("#privacy-badge")
        assert "deepseek" in text
        assert "100 % local" not in text
    finally:
        context.close()


def test_the_badge_refreshes_when_router_settings_are_saved(browser, server) -> None:
    providers_state = {"body": providers_body(LOCAL_ROWS)}
    settings_state = {"body": settings_body()}
    context, page = open_page(browser, server)
    puts = install_routes(page, providers_state, settings_state)
    try:
        page.goto(server.url, wait_until="domcontentloaded")
        page.wait_for_selector("#input", timeout=30000)
        assert "100 % local" in wait_badge(page)

        # Deuxième case de #router-settings : bascule cloud si le moteur local est muet.
        page.locator("#router-settings input[type=checkbox]").nth(1).check()
        page.locator("#router-settings button").click()
        page.wait_for_function(
            "() => document.getElementById('privacy-badge').textContent"
            ".toLowerCase().includes('ce tour peut sortir de la machine')",
            timeout=20000,
        )
        assert puts and puts[-1]["allow_remote_fallback"] is True
        assert "100 % local" not in page.inner_text("#privacy-badge")
    finally:
        context.close()
