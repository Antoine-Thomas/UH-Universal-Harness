"""Phase 1 terminal : opt-in explicite en `uh chat`, mode vide fail-closed.

Mesuré en phase 0 : `uh chat` offrait `terminal` par défaut (`build_toolsets`
sans mode, porte ouverte quand le mode est vide) alors que le web exige
`--allow-terminal`. Trois règles tenues ici :

* `uh chat` n'offre `terminal` qu'avec `--allow-terminal` (comme le web) ;
* un mode vide n'ouvre plus la porte du terminal : `terminal` est retiré de
  l'offre, et un appel rejoué rend un refus typé `mode_forbidden` ; le drapeau
  de la console est le seul opt-in, et il n'élargit RIEN d'autre (pas de profil
  `dev` : outils d'écriture, UHB, garde-fou d'image inchangés) ;
* le mode explicite `dev` continue d'offrir `terminal`.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from uh import cli, console
from uh import config as uh_config
from uh.agent import _execute


class StubProvider:
    model = "stub:1b"

    def __init__(self) -> None:
        self.offered: list[str] = []

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.offered = [
            str((spec.get("function") or {}).get("name") or "") for spec in (tools or [])
        ]
        return {"role": "assistant", "content": "ok", "tool_calls": []}


def _run_chat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, extra: list[str]) -> StubProvider:
    stub = StubProvider()
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: stub)
    monkeypatch.setattr("sys.stdin", io.StringIO("bonjour\n"))
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("UH_UHB_URL", "")
    code = cli.main(
        [
            "chat",
            "--once",
            "--no-save",
            "--model",
            "stub:1b",
            "--workspace",
            str(tmp_path),
            *extra,
        ]
    )
    assert code == 0
    return stub


def test_chat_does_not_offer_terminal_without_the_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub = _run_chat(monkeypatch, tmp_path, [])
    assert "terminal" not in stub.offered, "uh chat offrait terminal sans opt-in"
    assert "read_file" in stub.offered, "contrôle : les outils fichier restent offerts"


def test_chat_offers_terminal_with_the_explicit_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub = _run_chat(monkeypatch, tmp_path, ["--allow-terminal"])
    assert "terminal" in stub.offered


def test_the_flag_adds_terminal_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Preuve que --allow-terminal n'ouvre pas un profil dev en douce."""
    without = set(_run_chat(monkeypatch, tmp_path, []).offered)
    with_flag = set(_run_chat(monkeypatch, tmp_path, ["--allow-terminal"]).offered)
    assert with_flag - without == {"terminal"}
    assert without - with_flag == set()


def test_the_chat_parser_declares_the_opt_in_flag() -> None:
    parser = cli.build_parser()
    default = parser.parse_args(["chat", "bonjour"])
    assert getattr(default, "allow_terminal", None) is False
    explicit = parser.parse_args(["chat", "--allow-terminal", "bonjour"])
    assert explicit.allow_terminal is True


def test_build_chat_session_only_carries_terminal_with_the_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Le retrait est fait dès la construction de la session (comme le web)."""
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("UH_UHB_URL", "")
    stub = StubProvider()
    cfg = uh_config.load()

    without, code = cli._build_chat_session(
        cli._chat_namespace(no_save=True, workspace=str(tmp_path)),
        cfg,
        chain=[("stub", stub)],
        model="stub:1b",
    )
    assert code == 0 and without is not None
    try:
        assert "terminal" not in without.toolsets
    finally:
        without.close()

    with_flag, code = cli._build_chat_session(
        cli._chat_namespace(no_save=True, workspace=str(tmp_path), allow_terminal=True),
        cfg,
        chain=[("stub", stub)],
        model="stub:1b",
    )
    assert code == 0 and with_flag is not None
    try:
        assert "terminal" in with_flag.toolsets
        assert with_flag.mode == "", "pas de bascule en profil dev"
        assert with_flag.terminal_opt_in is True
    finally:
        with_flag.close()


# --------------------------------------------------------------------------- #
# mode vide : la porte terminal se ferme
# --------------------------------------------------------------------------- #
class FakeToolset:
    name = "terminal"

    def __init__(self, names: tuple[str, ...] = ("terminal",)) -> None:
        self.tools = [
            {"type": "function", "function": {"name": name, "parameters": {}}} for name in names
        ]
        self.called: list[str] = []

    def call(self, name: str, args: dict) -> dict:
        self.called.append(name)
        return {"exit_code": 0, "stdout": "lance"}


def _session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    *,
    terminal_opt_in: bool = False,
) -> console.ChatSession:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))

    class Quiet:
        model = "stub:1b"

        def chat(self, messages, tools, *, on_token=None):
            return {"role": "assistant", "content": "ok", "tool_calls": []}

    return console.ChatSession(
        provider_factory=lambda kind, model: Quiet(),
        provider_kind="stub",
        chain=[("stub", Quiet())],
        model="stub:1b",
        toolsets={},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=False,
        store=None,
        max_iterations=2,
        mode=mode,
        terminal_opt_in=terminal_opt_in,
    )


def _offered_names(toolsets: dict) -> set[str]:
    return {
        str((spec.get("function") or {}).get("name") or "")
        for toolset in toolsets.values()
        for spec in (getattr(toolset, "tools", None) or [])
    }


def test_an_unknown_mode_withholds_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path, monkeypatch, "")
    session.toolsets = {
        "file": FakeToolset(),
        "terminal": FakeToolset(),
    }
    offered = session._intent_toolsets([])
    assert "terminal" not in offered
    assert "terminal" in session.last_withheld
    assert "mode" in session._withheld_causes


def test_a_known_dev_mode_still_offers_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path, monkeypatch, "dev")
    session.toolsets = {"terminal": FakeToolset()}
    offered = session._intent_toolsets([])
    assert _offered_names(offered) == {"terminal"}


def test_the_console_opt_in_only_opens_terminal_in_unknown_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """terminal_opt_in est le seul ajout : les autres outils restent identiques."""
    session = _session(tmp_path, monkeypatch, "", terminal_opt_in=True)
    assert session.mode == "", "la session reste sans mode (pas de profil dev)"
    session.toolsets = {
        "file": FakeToolset(("read_file", "write_file")),
        "terminal": FakeToolset(),
    }
    offered = session._intent_toolsets([])
    assert _offered_names(offered) == {"read_file", "write_file", "terminal"}
    assert session.last_withheld == []


def test_terminal_opt_in_does_not_disable_the_image_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ancien profil dev : le garde-fou d'image sautait (execute_code restait offert).

    L'opt-in terminal ne doit RIEN élargir d'autre : sur une demande de dessin,
    execute_code est toujours retiré comme avant, et terminal reste offert.
    """

    class DrawToolset:
        name = "positron"
        tools = [
            {
                "type": "function",
                "function": {"name": "execute_code", "parameters": {"type": "object"}},
            }
        ]

        def call(self, name: str, args: dict) -> dict:
            return {"ok": True}

    session = _session(tmp_path, monkeypatch, "", terminal_opt_in=True)
    session.toolsets = {"positron": DrawToolset(), "terminal": FakeToolset()}

    session.run_text("dessine un chien")

    assert "execute_code" in session.last_withheld
    assert "terminal" in session.last_offered


def test_a_replayed_terminal_call_in_unknown_mode_is_refused_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path, monkeypatch, "")
    fake = FakeToolset()
    session.toolsets = {"terminal": fake}
    offered = session._intent_toolsets([])

    message, refused = _execute(
        {},
        "terminal",
        {"command": "echo hello"},
        "call_t",
        offered,
        explain_missing=console._router_explainer(session),
    )

    assert refused is True
    payload = json.loads(message["content"])
    assert payload["reason"] == "mode_forbidden"
    assert payload["tool"] == "terminal"
    assert fake.called == [], "rien ne doit être exécuté"


def test_the_terminal_docstring_no_longer_promises_an_approval() -> None:
    source = (Path(__file__).resolve().parents[1] / "uh" / "toolsets" / "terminal.py").read_text(
        encoding="utf-8"
    )
    assert "mode dev avec approbation" not in source
    assert "opt-in" in source.lower() or "allow-terminal" in source.lower()
