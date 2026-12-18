"""Consentement cloud depuis la bulle d'erreur : lecture, confirmation, puis PUT.

Le scénario est canné au niveau réseau : la première requête de chat renvoie la
trame ``error`` exacte du serveur, la seconde répond « voilà ». Le premier clic
sur l'action n'envoie AUCUNE requête (ni PUT ni chat) : il ouvre une confirmation
qui affiche l'avertissement du serveur et nomme le fournisseur. « J'accepte et
j'enregistre » envoie un seul PUT, avec consentement et le seul réglage concerné.
Le message n'est renvoyé qu'au clic sur « Renvoyer le message ».
"""

from __future__ import annotations

import json
import re

import pytest

from .conftest import open_app

pytestmark = pytest.mark.e2e

FALLBACK = (
    "omnirouter n'a pas répondu (transport) ; la bascule vers deepseek est un "
    "fournisseur cloud et n'a pas été tentée. Pour l'autoriser : UH_ALLOW_REMOTE_FALLBACK=1"
)
LOCAL_ONLY = (
    "router: remote providers are disabled (local-only). "
    "Enable them with: uh config set allow_remote true"
)
LOCKED = (
    "ollama n'a pas répondu (transport) ; la bascule vers deepseek est un "
    "fournisseur cloud et n'a pas été tentée. Interrupteur global actif : "
    "--local-only / UH_ALLOW_REMOTE=0."
)
WARNING = (
    "This prompt will leave your machine and be sent to a third-party service.\n"
    "  Free tiers routinely keep requests and may use them for training."
)


def blocked_frames(message: str) -> str:
    return (
        "event: open\ndata: {}\n\n"
        "event: error\ndata: " + json.dumps({"message": message}) + "\n\n"
        "event: done\ndata: {}\n\n"
    )


def success_frames() -> str:
    return (
        "event: open\ndata: {}\n\n"
        'event: token\ndata: {"text": "voilà"}\n\n'
        'event: answer\ndata: {"content": "voilà"}\n\n'
        "event: done\ndata: {}\n\n"
    )


class Wire:
    """Faux serveur : réglages + chat, comptés pour prouver qui part et quand."""

    def __init__(self, message: str) -> None:
        self.message = message
        self.settings = {
            "allow_remote": False,
            "allow_remote_fallback": False,
            "consent": False,
            "consent_date": "",
            "strategy": "priority",
            "extra_providers": "",
            "warning": WARNING,
        }
        self.puts: list[dict] = []
        self.chats: list[dict] = []

    def settings_route(self, route) -> None:
        if route.request.method == "PUT":
            sent = json.loads(route.request.post_data or "{}")
            self.puts.append(sent)
            self.settings.update(sent)
            if sent.get("consent"):
                self.settings["consent"] = True
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(self.settings),
        )

    def chat_route(self, route) -> None:
        self.chats.append(json.loads(route.request.post_data or "{}"))
        body = blocked_frames(self.message) if len(self.chats) == 1 else success_frames()
        route.fulfill(
            status=200,
            headers={"Content-Type": "text/event-stream"},
            body=body,
        )

    def open_blocked_turn(self, page):
        page.route(re.compile(r".*/api/router/settings$"), self.settings_route)
        page.route("**/api/sessions/*/chat", self.chat_route)
        page.fill("#input", "bonjour")
        page.press("#input", "Enter")
        bubble = page.locator("#messages .msg.failed").first
        bubble.wait_for(state="visible", timeout=20000)
        page.wait_for_function("() => !document.getElementById('send').disabled", timeout=20000)
        return bubble


def test_the_cloud_fallback_bubble_reads_before_it_writes(browser, make_server) -> None:
    server = make_server("home-fallback-consent")
    context, page = open_app(browser, server)
    wire = Wire(FALLBACK)
    try:
        bubble = wire.open_blocked_turn(page)

        sentence = bubble.locator(".content").inner_text()
        assert "la bascule vers le cloud est bloquée" in sentence
        assert "rien n'a quitté votre machine" in sentence
        assert "UH_ALLOW_REMOTE_FALLBACK" not in sentence, "pas de variable brute à l'écran"

        row = bubble.locator(".error-actions")
        labels = [text.strip() for text in row.locator("button").all_inner_texts()]
        assert labels == [
            "Autoriser la bascule cloud (enregistré dans la configuration)",
            "Recharger",
        ]

        action = bubble.get_by_role(
            "button", name="Autoriser la bascule cloud (enregistré dans la configuration)"
        )
        action.click()

        panel = bubble.locator(".error-consent")
        panel.wait_for(state="visible", timeout=10000)
        content = panel.inner_text()
        assert "third-party service" in content, "l'avertissement du serveur est affiché"
        assert "Free tiers routinely keep requests" in content
        assert "deepseek" in content, "le fournisseur visé est nommé"
        assert "enregistré dans la configuration" in content
        assert "à chaque conversation" in content

        assert wire.puts == [], "rien n'est écrit avant l'acceptation"
        assert len(wire.chats) == 1, "rien n'est renvoyé avant l'acceptation"

        accept = panel.get_by_role("button", name="J'accepte et j'enregistre")
        accept.click()
        resend = bubble.get_by_role("button", name="Renvoyer le message")
        resend.wait_for(state="visible", timeout=10000)

        assert wire.puts == [
            {"allow_remote": False, "allow_remote_fallback": True, "consent": True}
        ], "un seul PUT : le repli seul, avec consentement"
        assert len(wire.chats) == 1, "l'accord n'envoie pas le message tout seul"

        boxes = page.locator("#router-settings input[type=checkbox]")
        assert boxes.nth(1).is_checked(), "la case du repli suit enregistrement"
        assert not boxes.nth(0).is_checked(), "allow_remote n'est pas activé par ce refus"

        with page.expect_request("**/api/sessions/*/chat") as retried:
            resend.click()
        payload = json.loads(retried.value.post_data or "{}")
        assert payload["message"] == "bonjour"
        assert payload["retry"] is True, "le tour relancé ne duplique pas la question"

        page.wait_for_function(
            "() => document.getElementById('messages').innerText.includes('voilà')",
            timeout=20000,
        )
        assert len(wire.puts) == 1, "un seul PUT pour tout le parcours"
    finally:
        context.close()


def test_the_remote_refusal_bubble_reads_before_it_writes(browser, make_server) -> None:
    server = make_server("home-local-only-consent")
    context, page = open_app(browser, server)
    wire = Wire(LOCAL_ONLY)
    try:
        bubble = wire.open_blocked_turn(page)

        sentence = bubble.locator(".content").inner_text()
        assert "Les fournisseurs distants sont désactivés" in sentence
        assert "rien n'a été envoyé hors de votre machine" in sentence
        assert "uh config set" not in sentence, "aucune commande brute à l'écran"
        assert "allow_remote true" not in sentence

        row = bubble.locator(".error-actions")
        labels = [text.strip() for text in row.locator("button").all_inner_texts()]
        assert labels == [
            "Autoriser les fournisseurs distants (enregistré dans la configuration)",
            "Recharger",
        ]

        action = bubble.get_by_role(
            "button", name="Autoriser les fournisseurs distants (enregistré dans la configuration)"
        )
        action.click()
        panel = bubble.locator(".error-consent")
        panel.wait_for(state="visible", timeout=10000)
        content = panel.inner_text()
        assert "les fournisseurs distants du routeur" in content
        assert "enregistré dans la configuration" in content
        assert "à chaque conversation" in content
        assert wire.puts == []
        assert len(wire.chats) == 1

        panel.get_by_role("button", name="J'accepte et j'enregistre").click()
        bubble.get_by_role("button", name="Renvoyer le message").wait_for(
            state="visible", timeout=10000
        )
        assert wire.puts == [
            {"allow_remote": True, "allow_remote_fallback": False, "consent": True}
        ], "allow_remote seul est activé : le repli n'est pas demandé par ce refus"
        assert len(wire.chats) == 1

        boxes = page.locator("#router-settings input[type=checkbox]")
        assert boxes.nth(0).is_checked()
        assert not boxes.nth(1).is_checked()
    finally:
        context.close()


def test_the_local_only_kill_switch_offers_no_consent_button(browser, make_server) -> None:
    """Verrou global (--local-only / UH_ALLOW_REMOTE=0) : Recharger seul."""
    server = make_server("home-local-only-locked")
    context, page = open_app(browser, server)
    wire = Wire(LOCKED)
    try:
        bubble = wire.open_blocked_turn(page)

        sentence = bubble.locator(".content").inner_text()
        assert "interrupteur global local-only est actif" in sentence
        assert "UH_ALLOW_REMOTE_FALLBACK" not in sentence

        row = bubble.locator(".error-actions")
        labels = [text.strip() for text in row.locator("button").all_inner_texts()]
        assert labels == ["Recharger"], "aucun bouton ne promet de lever le verrou global"
        assert bubble.locator(".error-consent").count() == 0
        assert wire.puts == []
        assert len(wire.chats) == 1
    finally:
        context.close()


def test_cancel_writes_nothing_and_restores_the_action(browser, make_server) -> None:
    server = make_server("home-consent-cancel")
    context, page = open_app(browser, server)
    wire = Wire(FALLBACK)
    try:
        bubble = wire.open_blocked_turn(page)
        action = bubble.get_by_role(
            "button", name="Autoriser la bascule cloud (enregistré dans la configuration)"
        )
        action.click()
        panel = bubble.locator(".error-consent")
        panel.wait_for(state="visible", timeout=10000)
        panel.get_by_role("button", name="Annuler").click()
        panel.wait_for(state="detached", timeout=10000)

        assert wire.puts == [], "Annuler n'écrit rien"
        assert action.is_visible(), "le bouton d'origine revient"
        assert len(wire.chats) == 1
    finally:
        context.close()
