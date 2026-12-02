"""Une carte d'outil relue depuis l'historique dit la vérité sur l'exécution.

Mesure du 01/12 (capture C3, session 2037-dc37) : deux des trois appels
``execute_code`` avaient rendu ``{"ok": false, "exit_code": 1, "stderr": …}`` et la
carte affichait « ✓ terminé » ; le code s'affichait sur une ligne avec des ``\\n``
littéraux. Ce test passe par le **vrai point d'entrée** : une session stockée,
rendue par ``renderHistory`` au démarrage de ``uh web``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

from .conftest import Server, open_app  # noqa: E402

CODE = "import numpy as np\nplt.savefig('dog.png')\n"
FAILED = {
    "ok": False,
    "exit_code": 1,
    "stdout": "",
    "stderr": 'Traceback (most recent call last):\n  File "x.py", line 3\nValueError: boom',
    "duration_s": 1.25,
    "images": [],
}


def seed(home: Path) -> None:
    from uh.store import Store

    store = Store(home / "uh.db")
    try:
        session = store.create_session(title="preuve carte outil")
        store.append_message(session, {"role": "user", "content": "dessine un chien"})
        store.append_message(
            session,
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "execute_code",
                            "arguments": json.dumps({"code": CODE}),
                        },
                    }
                ],
            },
        )
        store.append_message(
            session,
            {
                "role": "tool",
                "name": "execute_code",
                "tool_call_id": "call_1",
                "content": json.dumps(FAILED),
            },
        )
        store.append_message(session, {"role": "assistant", "content": "l'echec est dit"})
    finally:
        store.close()


def test_a_failed_execution_is_rendered_as_failed(browser, make_server) -> None:
    server: Server = make_server(seed=seed)
    context, page = open_app(browser, server)
    try:
        card = page.locator(".tool-card").first
        card.wait_for(timeout=20000)
        label = card.locator(".state").text_content() or ""
        text = card.locator("pre").text_content() or ""

        assert "échoué" in label, f"etat affiche : {label!r}"
        assert "exit 1" in label, f"etat affiche : {label!r}"
        assert "aucun fichier produit" in label, f"etat affiche : {label!r}"
        assert "ValueError: boom" in text, f"la sortie n'est pas dans la carte : {text!r}"
        assert "import numpy as np\nplt.savefig" in text, f"le code n'est pas lisible : {text!r}"
        assert "\\n" not in text, f"les sauts de ligne sont restes echappes : {text!r}"
    finally:
        context.close()
