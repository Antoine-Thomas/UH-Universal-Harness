"""Les règles de la garde `pageerror`, sans navigateur.

Le job unitaire de la CI n'installe pas Playwright : ces règles doivent donc
pouvoir se prouver sans lui. Ce qui est vérifié ici :

- une erreur de code disparu est retenue, une erreur de transport ne l'est pas
  (mesure du 29/11 sur #94 : la garde a rougi sur « Failed to fetch ») ;
- la garde se branche sur le CONTEXTE, pas page par page : une page créée par
  `context.new_page()` ailleurs que dans `open_app` doit être couverte.
"""

from __future__ import annotations

from e2e.page_guard import guard_context, is_javascript_failure


def test_a_disappeared_name_is_a_failure() -> None:
    assert is_javascript_failure("ReferenceError: showSessionBanner is not defined")
    assert is_javascript_failure("TypeError: document.querySelector(...) is null")
    assert is_javascript_failure("Uncaught SyntaxError: Unexpected token '<'")
    assert is_javascript_failure("Can't find variable: loadSessions")


def test_a_transport_failure_is_not_a_disappeared_name() -> None:
    """Un serveur qui s'arrête n'est pas du code perdu ; un 401 est un sujet de test."""
    assert not is_javascript_failure("boot: status failed TypeError: Failed to fetch")
    assert not is_javascript_failure("net::ERR_CONNECTION_REFUSED at /api/status")
    assert not is_javascript_failure("NetworkError when attempting to fetch resource")


def test_the_guard_is_attached_to_the_context_not_to_one_page() -> None:
    """Une page ouverte par `context.new_page()` doit être couverte, pas seulement ``open_app``."""

    class FakePage:
        def __init__(self) -> None:
            self.events: list[str] = []

        def on(self, name: str, handler: object) -> None:
            self.events.append(name)

    class FakeContext:
        def __init__(self) -> None:
            self.pages = [FakePage()]
            self.listeners: dict[str, list[object]] = {}

        def on(self, name: str, handler: object) -> None:
            self.listeners.setdefault(name, []).append(handler)

    context = FakeContext()
    guard_context(context, [])

    assert "pageerror" in context.pages[0].events, "la page déjà ouverte est couverte"
    assert "console" in context.pages[0].events
    assert context.listeners.get("page"), "les pages futures passent par context.on('page')"

    later = FakePage()
    for handler in context.listeners["page"]:
        handler(later)  # type: ignore[operator]
    assert "pageerror" in later.events, "une page créée après le branchement est couverte"
