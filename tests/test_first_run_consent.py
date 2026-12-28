"""First-run consent: onboarding must run before any configured fallback chain."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from uh import cli, onboarding
from uh.providers import omnirouter


class _StubProvider:
    model = "stub:1b"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages, tools, *, on_token=None):
        self.calls += 1
        return {"role": "assistant", "content": "ok", "tool_calls": []}


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    # Set a real value so monkeypatch records an undo for cli.main("--local-only"),
    # which mutates os.environ directly; teardown restores the original None.
    monkeypatch.setenv("UH_ALLOW_REMOTE", "1")


def _configure_router(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure a real-looking OmniRouter dotenv in an isolated HOME."""
    for name in (
        "UH_OMNIROUTER_URL",
        "OMNIROUTE_BASE_URL",
        "UH_OMNIROUTER_API_KEY",
        "OMNIROUTE_API_KEY",
        "UH_OMNIROUTER_CONFIG",
    ):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "dot-home"
    (home / ".omniroute").mkdir(parents=True)
    env_file = home / ".omniroute" / ".env"
    env_file.write_text(
        "BASE_URL=http://127.0.0.1:20128\nOMNIROUTE_API_KEY=dummy-key\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(omnirouter, "ENV_FILE", env_file)
    return env_file


def _fake_session(record: dict):
    def fake_session(args, cfg, *, chain=None, model=None, announce=True):
        record["chain"] = chain
        record["model"] = model
        return None, 0

    return fake_session


def _onboard_wrapper(
    monkeypatch: pytest.MonkeyPatch,
    *,
    answer: str,
    pulled: list[str],
    router_probe: bool = True,
    keys_reader: dict | None = None,
    router_calls: list[bool] | None = None,
) -> list[dict]:
    real_choose = onboarding.choose_provider
    calls: list[dict] = []

    def fake_pull(name: str, callback) -> None:
        pulled.append(name)

    def wrapped(*, pull_default_model: bool = False, local_only: bool = False):
        calls.append({"pull_default_model": pull_default_model, "local_only": local_only})
        if router_calls is not None:

            def router_probe_fn() -> bool:
                router_calls.append(True)
                return router_probe

        else:

            def router_probe_fn() -> bool:
                return router_probe

        return real_choose(
            stream=io.StringIO(),
            input_fn=lambda prompt: answer,
            ollama_probe=lambda: [],
            pull=fake_pull,
            router_probe=router_probe_fn,
            keys_reader=(lambda: keys_reader) if keys_reader is not None else (lambda: {}),
            pull_default_model=pull_default_model,
            local_only=local_only,
        )

    monkeypatch.setattr(onboarding, "choose_provider", wrapped)
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    monkeypatch.setattr(onboarding, "first_run_requires_onboarding", lambda: True)
    return calls


def test_configured_router_does_not_skip_consent_and_yes_pulls_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_router(tmp_path, monkeypatch)
    pulled: list[str] = []
    prompt_seen: list[str] = []
    real_choose = onboarding.choose_provider

    def tracking_choose(*, pull_default_model: bool = False, local_only: bool = False):
        prompt_seen.append("called")
        return real_choose(
            stream=io.StringIO(),
            input_fn=lambda prompt: prompt_seen.append(prompt) or "o",
            ollama_probe=lambda: [],
            pull=lambda name, cb: pulled.append(name),
            router_probe=lambda: True,
            keys_reader=lambda: {},
            pull_default_model=pull_default_model,
            local_only=local_only,
        )

    monkeypatch.setattr(onboarding, "choose_provider", tracking_choose)
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    monkeypatch.setattr(onboarding, "first_run_requires_onboarding", lambda: True)
    monkeypatch.setattr(sys, "stdin", _Tty(""))
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    record: dict = {}
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))

    def forbidden_chain(*args, **kwargs):
        raise AssertionError("_build_chain must not run before first-run consent")

    monkeypatch.setattr(cli, "_build_chain", forbidden_chain)
    assert cli.main([]) == 0
    assert pulled == ["qwen2.5:0.5b"]
    assert any("Télécharger qwen2.5:0.5b (~400 Mo) ? [o/N]" in item for item in prompt_seen)
    assert record["model"] == "qwen2.5:0.5b"


def test_refusal_with_configured_router_downloads_nothing_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_router(tmp_path, monkeypatch)
    pulled: list[str] = []
    calls = _onboard_wrapper(
        monkeypatch,
        answer="n",
        pulled=pulled,
        router_probe=True,
        keys_reader={
            "omnirouter": {"base_url": "http://127.0.0.1:20128", "model": "auto/best-free"}
        },
    )
    monkeypatch.setattr(sys, "stdin", _Tty(""))
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    record: dict = {}
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(
        cli,
        "_build_chain",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("chain built too early")),
    )
    assert cli.main([]) == 0
    assert pulled == []
    assert onboarding.default_model_refused()
    assert calls == [{"pull_default_model": False, "local_only": False}]
    assert record["chain"][0][0] == "omnirouter"


def test_noninteractive_console_without_flag_stays_fail_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[bool] = []
    monkeypatch.setattr(
        onboarding, "first_run_requires_onboarding", lambda: called.append(True) or True
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert cli.main([]) == 0
    out = capsys.readouterr()
    assert "usage: uh" in out.out
    assert called == [], "non-interactive uh without the flag never reaches onboarding"


def test_pull_default_model_flag_reaches_onboarding_before_router_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_router(tmp_path, monkeypatch)
    pulled: list[str] = []
    calls = _onboard_wrapper(monkeypatch, answer="never-read", pulled=pulled)
    monkeypatch.setattr(sys, "stdin", _Tty(""))
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    record: dict = {}
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(
        cli,
        "_build_chain",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("chain built too early")),
    )
    assert cli.main(["--pull-default-model"]) == 0
    assert pulled == ["qwen2.5:0.5b"]
    assert calls == [{"pull_default_model": True, "local_only": False}]


def test_local_only_never_selects_or_probes_configured_router(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_router(tmp_path, monkeypatch)
    pulled: list[str] = []
    router_calls: list[bool] = []
    calls = _onboard_wrapper(
        monkeypatch,
        answer="n",
        pulled=pulled,
        router_probe=True,
        keys_reader={
            "omnirouter": {"base_url": "http://127.0.0.1:20128", "model": "auto/best-free"}
        },
        router_calls=router_calls,
    )
    monkeypatch.setattr(sys, "stdin", _Tty(""))
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    monkeypatch.setattr(
        cli,
        "_build_chain",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("chain built too early")),
    )
    assert cli.main(["--local-only"]) == 1
    assert pulled == []
    assert router_calls == [], "the configured router probe must not run in local-only mode"
    assert calls == [{"pull_default_model": False, "local_only": True}]


def test_isolated_home_without_router_keeps_prompt_and_download_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "no-omnirouter.env"
    monkeypatch.setattr(omnirouter, "ENV_FILE", missing)
    for name in (
        "UH_OMNIROUTER_URL",
        "OMNIROUTE_BASE_URL",
        "UH_OMNIROUTER_API_KEY",
        "OMNIROUTE_API_KEY",
        "UH_OMNIROUTER_CONFIG",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(onboarding, "_ollama_is_up", lambda: True)
    pulled: list[str] = []
    prompts: list[str] = []
    choice = onboarding.choose_provider(
        stream=io.StringIO(),
        input_fn=lambda prompt: prompts.append(prompt) or "o",
        ollama_probe=lambda: [],
        pull=lambda name, cb: pulled.append(name),
        router_probe=lambda: False,
        keys_reader=lambda: {},
    )
    assert choice is not None and choice.kind == "ollama"
    assert choice.source == "ollama-pulled"
    assert pulled == ["qwen2.5:0.5b"]
    assert prompts and "Télécharger qwen2.5:0.5b (~400 Mo) ? [o/N]" in prompts[0]


def test_existing_local_model_skips_onboarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", _Tty(""))
    monkeypatch.setattr(onboarding, "first_run_requires_onboarding", lambda: False)
    monkeypatch.setattr(
        onboarding,
        "choose_provider",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("onboarding must be skipped")),
    )
    stub = _StubProvider()
    built: list[bool] = []

    def fake_chain(*args, **kwargs):
        built.append(True)
        return [("ollama", stub)], "qwen3:8b"

    monkeypatch.setattr(cli, "_build_chain", fake_chain)
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session({}))
    assert cli.main([]) == 0
    assert built == [True]


def test_explicit_chat_fallback_remains_available_for_direct_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure_router(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "list_models", lambda: [])
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    chain, model = cli._build_chain(None, None)
    assert [kind for kind, _ in chain] == ["omnirouter"]
    assert "fallback: ollama -> omnirouter" in capsys.readouterr().err
    assert model


def test_first_run_output_never_announces_router_fallback_before_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure_router(tmp_path, monkeypatch)
    pulled: list[str] = []
    _onboard_wrapper(monkeypatch, answer="n", pulled=pulled)
    monkeypatch.setattr(sys, "stdin", _Tty(""))
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session({}))
    monkeypatch.setattr(
        cli,
        "_build_chain",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("chain built too early")),
    )
    assert cli.main([]) == 0
    captured = capsys.readouterr()
    assert "fallback: ollama -> omnirouter" not in captured.err
    assert pulled == []


def test_local_only_preserves_explicit_installed_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = [{"name": "qwen2.5:7b"}, {"name": "qwen2.5:0.5b"}, {"name": "qwen3:8b"}]
    calls: list[tuple[str, str]] = []
    record: dict = {}
    monkeypatch.setattr(cli, "list_models", lambda: models)
    monkeypatch.setattr(
        cli, "_make_provider", lambda kind, model: calls.append((kind, model)) or _StubProvider()
    )
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(
        onboarding,
        "choose_provider",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("onboarding must not run")),
    )
    assert cli.main(["chat", "--local-only", "--model", "qwen2.5:7b", "--once"]) == 0
    assert calls == [("ollama", "qwen2.5:7b")]
    assert record["model"] == "qwen2.5:7b"
    assert [kind for kind, _ in record["chain"]] == ["ollama"]


def test_local_only_preserves_configured_installed_default_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = [{"name": "qwen2.5:7b"}, {"name": "qwen2.5:0.5b"}]
    calls: list[tuple[str, str]] = []
    record: dict = {}
    monkeypatch.setattr(cli, "_load_config", lambda args: {"default_model": "qwen2.5:7b"})
    monkeypatch.setattr(cli, "list_models", lambda: models)
    monkeypatch.setattr(
        cli, "_make_provider", lambda kind, model: calls.append((kind, model)) or _StubProvider()
    )
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(
        onboarding,
        "choose_provider",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("onboarding must not run")),
    )
    assert cli.main(["--local-only", "chat", "--once"]) == 0
    assert calls == [("ollama", "qwen2.5:7b")]
    assert record["model"] == "qwen2.5:7b"


def test_local_only_explicit_missing_model_refuses_without_substitution(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    models = [{"name": "qwen2.5:7b"}, {"name": "qwen3:8b"}]
    calls: list[tuple[str, str]] = []
    onboarded: list[dict] = []
    monkeypatch.setattr(cli, "list_models", lambda: models)
    monkeypatch.setattr(
        cli, "_make_provider", lambda kind, model: calls.append((kind, model)) or _StubProvider()
    )
    monkeypatch.setattr(
        onboarding, "choose_provider", lambda **kwargs: onboarded.append(kwargs) or None
    )
    assert cli.main(["chat", "--local-only", "--model", "absent:1b", "--once"]) == 1
    out = capsys.readouterr()
    assert "modèle local demandé introuvable : absent:1b" in out.err
    assert calls == []
    assert onboarded == []


def test_local_only_without_model_still_onboards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []
    onboarded: list[tuple[bool, bool]] = []
    record: dict = {}

    def fake_choose(*, pull_default_model: bool = False, local_only: bool = False):
        onboarded.append((pull_default_model, local_only))
        return onboarding.Choice("ollama", "qwen2.5:7b", "ollama-existing")

    monkeypatch.setattr(cli, "_load_config", lambda args: {})
    monkeypatch.setattr(cli, "list_models", lambda: [])
    monkeypatch.setattr(
        cli, "_make_provider", lambda kind, model: calls.append((kind, model)) or _StubProvider()
    )
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(onboarding, "choose_provider", fake_choose)
    assert cli.main(["--local-only", "chat", "--once"]) == 0
    assert onboarded == [(False, True)]
    assert calls == [("ollama", "qwen2.5:7b")]


def test_allow_remote_zero_preserves_explicit_local_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = [{"name": "qwen2.5:7b"}, {"name": "qwen2.5:0.5b"}]
    calls: list[tuple[str, str]] = []
    record: dict = {}
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    monkeypatch.setattr(cli, "list_models", lambda: models)
    monkeypatch.setattr(
        cli, "_make_provider", lambda kind, model: calls.append((kind, model)) or _StubProvider()
    )
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(
        onboarding,
        "choose_provider",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("onboarding must not run")),
    )
    assert cli.main(["chat", "--model", "qwen2.5:7b", "--once"]) == 0
    assert calls == [("ollama", "qwen2.5:7b")]
    assert record["model"] == "qwen2.5:7b"


def test_local_only_ignores_a_configured_cloud_default_for_local_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []
    onboarded: list[dict] = []
    record: dict = {}
    monkeypatch.setattr(cli, "_load_config", lambda args: {"default_model": "deepseek-flash"})
    monkeypatch.setattr(cli, "list_models", lambda: [{"name": "qwen2.5:7b"}])
    monkeypatch.setattr(
        cli, "_make_provider", lambda kind, model: calls.append((kind, model)) or _StubProvider()
    )
    monkeypatch.setattr(cli, "_build_chat_session", _fake_session(record))
    monkeypatch.setattr(
        onboarding,
        "choose_provider",
        lambda **kwargs: (
            onboarded.append(kwargs) or onboarding.Choice("ollama", "qwen2.5:7b", "ollama-existing")
        ),
    )
    assert cli.main(["--local-only", "chat", "--once"]) == 0
    assert onboarded == [{"pull_default_model": False, "local_only": True}]
    assert calls == [("ollama", "qwen2.5:7b")]
    assert record["model"] == "qwen2.5:7b"
