"""First-run provider selection: one test per branch (no network, no download)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from uh import keys as keys_mod
from uh import onboarding
from uh.providers import ProviderError


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("UH_HOME", str(path))
    return path


def test_branch_a_uses_an_installed_model(home: Path) -> None:
    choice = onboarding.choose_provider(
        stream=io.StringIO(),
        ollama_probe=lambda: ["qwen3:8b", "qwen2.5:0.5b"],
        router_probe=lambda: False,
        keys_reader=lambda: {},
    )
    assert choice is not None
    assert (choice.kind, choice.model, choice.source) == ("ollama", "qwen3:8b", "ollama-existing")


def test_branch_b_asks_before_downloading_and_remembers_a_refusal(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    asked: list[str] = []
    pulled: list[str] = []

    def fake_input(prompt: str) -> str:
        asked.append(prompt)
        return "n"

    stream = io.StringIO()
    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=fake_input,
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )

    assert choice is not None and choice.kind == "omnirouter"
    assert pulled == [], "a refusal must not download anything"
    assert (
        asked
        and "Aucun modèle local trouvé. Télécharger qwen2.5:0.5b (~400 Mo) ? [o/N]" in asked[0]
    )
    assert onboarding.default_model_refused()
    output = stream.getvalue()
    assert "Téléchargement refusé" in output
    assert "Refus mémorisé" in output

    # Second launch: the remembered refusal is not asked again.
    again_asked: list[str] = []
    again = onboarding.choose_provider(
        stream=io.StringIO(),
        input_fn=lambda prompt: again_asked.append(prompt) or "o",
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )
    assert again is not None and again.kind == "omnirouter"
    assert again_asked == [] and pulled == []


@pytest.mark.parametrize("answer", ["", "   ", "peut-être", "no"])
def test_an_empty_or_unclear_answer_is_not_remembered(
    home: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    pulled: list[str] = []
    stream = io.StringIO()

    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=lambda prompt: answer,
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )

    assert choice is not None and choice.kind == "omnirouter"
    assert pulled == []
    assert not onboarding.default_model_refused(), "seul un refus explicite est mémorisé"
    assert not (home / "onboarding.json").exists()
    assert "pas maintenant" in stream.getvalue()


def test_eof_at_the_prompt_is_not_remembered(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    pulled: list[str] = []
    stream = io.StringIO()

    def eof(prompt: str) -> str:
        raise EOFError

    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=eof,
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )

    assert choice is not None and choice.kind == "omnirouter"
    assert pulled == []
    assert not onboarding.default_model_refused()
    assert not (home / "onboarding.json").exists()
    assert "pas maintenant" in stream.getvalue()


def test_branch_b_pulls_after_an_explicit_yes_with_progress(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    pulled: list[str] = []

    def fake_pull(name: str, cb) -> None:
        pulled.append(name)
        cb({"status": "pulling", "completed": 200_000_000, "total": 400_000_000})

    stream = io.StringIO()
    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=lambda prompt: "o",
        ollama_probe=lambda: [],
        pull=fake_pull,
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )

    assert choice is not None
    assert (choice.kind, choice.model, choice.source) == (
        "ollama",
        "qwen2.5:0.5b",
        "ollama-pulled",
    )
    assert pulled == ["qwen2.5:0.5b"]
    output = stream.getvalue()
    assert "50%" in output and "200.0 Mo" in output and "400.0 Mo" in output


def test_branch_b_non_interactive_without_flag_never_downloads(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    pulled: list[str] = []
    stream = io.StringIO()

    choice = onboarding.choose_provider(
        stream=stream,
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )

    assert choice is not None and choice.kind == "omnirouter"
    assert pulled == []
    assert not onboarding.default_model_refused(), "non-interactive skip is not a refusal"
    assert "non interactif" in stream.getvalue()


def test_branch_b_explicit_flag_downloads_without_prompt(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    pulled: list[str] = []
    stream = io.StringIO()

    choice = onboarding.choose_provider(
        stream=stream,
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: False,
        keys_reader=lambda: {},
        pull_default_model=True,
    )

    assert choice is not None and choice.source == "ollama-pulled"
    assert pulled == ["qwen2.5:0.5b"]
    assert "--pull-default-model" in stream.getvalue()


def test_a_refusal_write_failure_is_reported_without_blocking(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)

    def broken_refusal() -> Path:
        raise OSError("disque en lecture seule")

    monkeypatch.setattr(onboarding, "remember_default_model_refusal", broken_refusal)
    pulled: list[str] = []
    stream = io.StringIO()
    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=lambda prompt: "n",
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )
    assert choice is not None and choice.kind == "omnirouter"
    assert pulled == []
    output = stream.getvalue()
    assert "Refus non mémorisé" in output and "disque en lecture seule" in output
    assert "Refus mémorisé" not in output


def test_the_cli_console_noninteractive_only_onboards_with_the_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from uh import cli

    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    seen: list[bool] = []

    def fake_choose(*, pull_default_model: bool = False) -> onboarding.Choice:
        seen.append(pull_default_model)
        return onboarding.Choice("ollama", "qwen2.5:0.5b", "ollama-pulled", "pulled")

    monkeypatch.setattr(onboarding, "choose_provider", fake_choose)
    monkeypatch.setattr(
        cli, "_build_chain", lambda *a, **k: (_ for _ in ()).throw(ProviderError("none"))
    )
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: object())
    captured: dict[str, object] = {}

    def fake_session(args, cfg, *, chain=None, model=None, announce=True):
        captured["model"] = model
        return None, 0

    monkeypatch.setattr(cli, "_build_chat_session", fake_session)
    assert cli.main([]) == 0
    assert seen == [], "piped uh must stay help-only without the explicit flag"
    assert cli.main(["--pull-default-model"]) == 0
    assert seen == [True]
    assert captured["model"] == "qwen2.5:0.5b"


def test_the_cli_chat_with_the_flag_onboards_on_first_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from uh import cli

    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    seen: list[bool] = []

    def fake_choose(*, pull_default_model: bool = False) -> onboarding.Choice:
        seen.append(pull_default_model)
        return onboarding.Choice("ollama", "qwen2.5:0.5b", "ollama-pulled", "pulled")

    monkeypatch.setattr(onboarding, "choose_provider", fake_choose)
    monkeypatch.setattr(cli, "_load_config", lambda args: {})
    monkeypatch.setattr(
        cli, "_build_chain", lambda *a, **k: (_ for _ in ()).throw(ProviderError("none"))
    )
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: object())
    captured: dict[str, object] = {}

    def fake_session(args, cfg, *, chain=None, model=None, announce=True):
        captured["model"] = model
        return None, 0

    monkeypatch.setattr(cli, "_build_chat_session", fake_session)
    assert cli.main(["chat", "--once"]) == 0
    assert seen == [], "without the flag chat never onboards or downloads"
    for argv in (
        ["chat", "--once", "--pull-default-model"],
        ["--pull-default-model", "chat", "--once"],
    ):
        seen.clear()
        captured.clear()
        assert cli.main(argv) == 0
        assert seen == [True], f"the flag was lost for {argv}"
        assert captured["model"] == "qwen2.5:0.5b"


def test_the_cli_parser_exposes_pull_default_model() -> None:
    from uh import cli

    parser = cli.build_parser()
    assert parser.parse_args(["--pull-default-model"]).pull_default_model is True
    after = parser.parse_args(["chat", "--pull-default-model"])
    assert after.pull_default_model is True
    before = parser.parse_args(["--pull-default-model", "chat"])
    assert before.pull_default_model is True, "the chat subparser must not reset the root flag"
    assert parser.parse_args(["chat"]).pull_default_model is False


def test_branch_b_pull_failure_falls_through_to_the_router(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)

    def failing_pull(name: str, cb) -> None:
        raise ProviderError("boom")

    stream = io.StringIO()
    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=lambda prompt: "o",
        ollama_probe=lambda: [],
        pull=failing_pull,
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )

    assert "échec du téléchargement : boom" in stream.getvalue()
    assert choice is not None and choice.kind == "omnirouter"


def test_branch_c_uses_a_running_router(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: False)
    choice = onboarding.choose_provider(
        stream=io.StringIO(),
        ollama_probe=lambda: [],
        router_probe=lambda: True,
        keys_reader=lambda: {},
    )
    assert choice is not None
    assert (choice.kind, choice.source) == ("omnirouter", "omnirouter")


def test_branch_d_uses_an_already_configured_provider(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: False)
    choice = onboarding.choose_provider(
        stream=io.StringIO(),
        ollama_probe=lambda: [],
        router_probe=lambda: False,
        keys_reader=lambda: {"groq": {"base_url": "https://api.groq.com/openai/v1", "model": "m"}},
    )
    assert choice is not None
    assert (choice.kind, choice.model, choice.source) == ("groq", "m", "user-provider")


def test_branch_d_skips_a_dead_loopback_provider(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un qwen4 local déclaré mais arrêté n'est pas choisi au premier lancement."""
    import uh.providers_admin as admin

    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: False)
    monkeypatch.setattr(admin, "local_provider_answers", lambda url, timeout=0.5: False)
    choice = onboarding.choose_provider(
        stream=io.StringIO(),
        ollama_probe=lambda: [],
        router_probe=lambda: False,
        keys_reader=lambda: {
            "qwen4": {"base_url": "http://127.0.0.1:8000", "model": "qwen4"},
        },
    )
    assert choice is None


def test_branch_e_without_a_tty_returns_none_and_prints_hints(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a TTY
    stream = io.StringIO()

    choice = onboarding.choose_provider(
        stream=stream,
        ollama_probe=lambda: [],
        router_probe=lambda: False,
        keys_reader=lambda: {},
    )

    assert choice is None
    output = stream.getvalue()
    assert "openrouter.ai/keys" in output
    assert "groq" not in output  # Groq left the catalogue and the hints
    assert "not a terminal" in output


def test_branch_e_guided_setup_saves_the_key_without_printing_it(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: False)

    class FakeTty(io.StringIO):
        def isatty(self) -> bool:  # noqa: D102
            return True

    monkeypatch.setattr(sys, "stdin", FakeTty(""))
    answers = iter(
        ["groq", "https://api.groq.com/openai/v1", "llama-3.1-8b-instant", "sk-test-SECRET"]
    )
    stream = io.StringIO()

    choice = onboarding.choose_provider(
        stream=stream,
        input_fn=lambda prompt: next(answers),
        ollama_probe=lambda: [],
        router_probe=lambda: False,
        keys_reader=lambda: {},
    )

    assert choice is not None
    assert (choice.kind, choice.model, choice.source) == ("groq", "llama-3.1-8b-instant", "guided")
    saved = keys_mod.get_provider("groq")
    assert saved is not None and saved["key"] == "sk-test-SECRET"
    assert "sk-test-SECRET" not in stream.getvalue(), "the key must never be echoed"
    assert keys_mod.keys_path().is_file()
