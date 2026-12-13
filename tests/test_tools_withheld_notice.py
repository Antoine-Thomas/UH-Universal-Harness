"""Ce qu'un tour ne propose pas doit être dit, avec sa cause (U7 bis).

Mesuré le 11/12 : en mode ``dev`` comme en mode ``chat``, ``execute_code`` était
retiré du tour et le journal disait ``withheld=['web_image_search', 'execute_code']``
— l'utilisateur, lui, lisait « récupérez un peu de VRAM ». Le cadre
``tools_withheld`` porte la liste et la cause, une fois par tour : « mode »
(la lecture seule se règle en changeant de mode) ou « image » (aucun moteur,
changer de mode n'y change rien).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest

from uh import config as uh_config
from uh import console


class FakeToolset:
    """Un catalogue minimal : deux outils, dont un qui écrit."""

    name = "code"
    tools: List[Dict[str, Any]] = [
        {"type": "function", "function": {"name": "execute_code", "description": ""}},
        {"type": "function", "function": {"name": "read_file", "description": ""}},
    ]

    def call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return {"ok": True}


def make_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str) -> tuple[Any, list]:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    events: list = []
    session = console.ChatSession(
        provider_factory=lambda kind, model: object(),
        provider_kind="stub",
        chain=[("stub", object())],
        model="stub:1b",
        toolsets={"code": FakeToolset()},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=False,
        store=None,
        max_iterations=1,
        mode=mode,
    )
    session.events = events.append
    return session, events


def frames(events: list, kind: str) -> list:
    return [event for event in events if event.get("type") == kind]


def test_read_only_mode_names_the_tool_and_the_way_out(tmp_path, monkeypatch) -> None:
    session, events = make_session(tmp_path, monkeypatch, "chat")

    session._intent_toolsets([{"role": "user", "content": "dessine un chien"}])

    said = frames(events, "tools_withheld")
    assert len(said) == 1, events
    assert "execute_code" in said[0]["tools"]
    assert said[0]["causes"] == ["mode"], "c'est le mode qui a retiré l'outil"
    assert said[0]["mode"] == "chat"


def test_a_drawing_request_in_dev_withholds_nothing(tmp_path, monkeypatch) -> None:
    """Décision inversée le 12/12 au soir (GO opérateur : « le mode dev est souverain »).

    L'ancien test exigeait, en mode dev, un cadre `tools_withheld` de cause
    « image » : `execute_code` était retiré et annoncé. Mesure du 12/12 au soir, sur
    les captures de l'utilisateur : ce retrait empêchait tout dessin par code, et le
    modèle répondait « je n'ai pas la capacité de dessiner des images ». En mode qui
    écrit, plus rien n'est retiré — donc rien n'est annoncé.
    """
    session, events = make_session(tmp_path, monkeypatch, "dev")

    session._intent_toolsets([{"role": "user", "content": "dessine moi un chien"}])

    assert frames(events, "tools_withheld") == [], events


def test_an_ordinary_turn_says_nothing(tmp_path, monkeypatch) -> None:
    session, events = make_session(tmp_path, monkeypatch, "dev")

    session._intent_toolsets([{"role": "user", "content": "bonjour"}])

    assert frames(events, "tools_withheld") == []


def test_the_frame_is_sent_once_per_turn_even_when_toolsets_are_offered_twice(
    tmp_path, monkeypatch
) -> None:
    session, events = make_session(tmp_path, monkeypatch, "chat")
    history = [{"role": "user", "content": "dessine un chien"}]

    session._intent_toolsets(history)
    session._intent_toolsets(history)  # une relance ré-offre les outils

    assert len(frames(events, "tools_withheld")) == 1


def test_a_session_built_without_init_still_offers_its_tools() -> None:
    """``ChatSession.__new__`` est l'entrée des tests et du harnais de diagnostic.

    Ils ne posent que ce qu'ils utilisent : annoncer un retrait ne doit donc pas
    dépendre d'un attribut que ``__init__`` aurait posé (mesuré le 11/12, CI de la
    PR #146 : trois tests de câblage en ``AttributeError``).
    """
    toolset = FakeToolset()
    session = console.ChatSession.__new__(console.ChatSession)
    session.toolsets = {"code": toolset}
    console_like: Any = type(
        "Console", (), {"detail": lambda *a: None, "errout": lambda *a: None}
    )()
    session.console = console_like

    offered = session._intent_toolsets([{"role": "user", "content": "fais un graphique"}])

    assert offered["code"] is toolset
