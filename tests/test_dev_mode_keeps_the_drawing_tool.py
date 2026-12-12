"""En mode dev, « dessine un chien en vectoriel » garde `execute_code`.

Mesure du 12/12 au soir (captures de l'utilisateur) : en mode « dev », une demande
de dessin déclenchait le garde-fou visuel, `execute_code` était retiré du tour, et
le modèle répondait « je n'ai pas la capacité de dessiner des images » — alors que
le mode d'atelier existe précisément pour ça. Deux corrections sont tenues ici :

* le garde-fou ne s'applique plus qu'aux modes en lecture seule ;
* une demande qui nomme le *moyen* de dessiner (vectoriel, SVG, matplotlib,
  python, ASCII) n'est pas une demande de fabrication d'image.
"""

from __future__ import annotations

from pathlib import Path

from uh import config as uh_config
from uh import console, intent


class DrawToolset:
    """Un seul outil qui exécute du code — ce que le mode dev offre."""

    name = "positron"
    tools = [
        {
            "type": "function",
            "function": {
                "name": "execute_code",
                "description": "run a snippet",
                "parameters": {"type": "object", "properties": {"code": {"type": "string"}}},
            },
        }
    ]

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def call(self, name: str, args: dict) -> dict:
        self.calls.append((name, args))
        return {"ok": True, "stdout": ""}


class ScriptedProvider:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.calls.append([dict(message) for message in messages])
        return {"role": "assistant", "content": "voilà"}


def _session(tmp_path: Path, mode: str) -> tuple[console.ChatSession, ScriptedProvider]:
    provider = ScriptedProvider()
    session = console.ChatSession(
        provider_factory=lambda kind, model: provider,
        provider_kind="stub",
        chain=[("stub", provider)],
        model="stub:1b",
        toolsets={"positron": DrawToolset()},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=False,
        store=None,
        max_iterations=2,
        mode=mode,
    )
    return session, provider


def test_a_vector_drawing_request_is_code_not_an_image() -> None:
    assert intent.wants_generation("dessine un chien en vectoriel") is False
    assert intent.wants_generation("fais un chien en SVG") is False
    assert intent.wants_generation("trace le chien avec matplotlib") is False
    assert intent.wants_generation("dessine-le en ascii") is False


def test_a_plain_drawing_request_still_asks_for_an_image() -> None:
    assert intent.wants_generation("dessine un chien") is True
    assert intent.wants_generation("génère une image de chien") is True


def test_dev_mode_keeps_execute_code_for_a_drawing_request(tmp_path: Path) -> None:
    session, _ = _session(tmp_path, "dev")

    session.run_text("dessine un chien en vectoriel")

    assert session.last_withheld == [], (
        "le mode d'atelier est souverain : un rendu de code est ce qu'il sert à faire"
    )


def test_the_guard_still_applies_when_no_mode_is_set(tmp_path: Path) -> None:
    """Le comportement historique reste intact là où le mode n'est pas nommé."""
    session, _ = _session(tmp_path, "")

    session.run_text("dessine un chien")

    assert session.last_withheld == ["execute_code"]
