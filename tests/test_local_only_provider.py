"""P1 : --local-only doit refuser un fournisseur distant explicite avant tout appel."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from uh import cli


class _StubProvider:
    model = "stub:1b"

    def chat(self, messages, tools, *, on_token=None):
        raise AssertionError("no provider call is allowed in local-only")


class _SimulatedRemoteProvider:
    model = "deepseek-chat"
    base_url = "https://api.deepseek.com"

    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    def chat(self, messages, tools, *, on_token=None):
        self.calls.append("remote-provider.chat")
        return {"role": "assistant", "content": "should never be called", "tool_calls": []}


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("UH_ALLOW_REMOTE", "1")


def _forbid_provider(*args, **kwargs):
    raise AssertionError("_make_provider must not be called for a refused remote provider")


@pytest.mark.parametrize(
    "provider", ["deepseek", "cloudflare", "huggingface", "omnirouter", "router"]
)
def test_local_only_refuses_explicit_remote_provider_before_any_call(
    provider: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_make_provider", _forbid_provider)
    code = cli.main(
        [
            "chat",
            "--local-only",
            "--provider",
            provider,
            "--workspace",
            str(tmp_path),
            "--once",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert provider in err
    assert "local-only" in err


def test_allow_remote_zero_refuses_explicit_remote_provider_before_any_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    monkeypatch.setattr(cli, "_make_provider", _forbid_provider)
    code = cli.main(
        [
            "chat",
            "--provider",
            "deepseek",
            "--workspace",
            str(tmp_path),
            "--once",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "deepseek" in err
    assert "local-only" in err


def test_local_only_refuses_explicit_remote_provider_with_simulated_provider_and_network_spy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider_calls: list[str] = []
    network_calls: list[str] = []

    def simulated_provider(kind: str, model: str) -> _SimulatedRemoteProvider:
        return _SimulatedRemoteProvider(provider_calls)

    def spy_send(self, request, *args, **kwargs):
        network_calls.append(str(request.url))
        raise AssertionError("network request attempted in local-only")

    monkeypatch.setattr(cli, "_make_provider", simulated_provider)
    monkeypatch.setattr(httpx.Client, "send", spy_send)
    code = cli.main(
        [
            "chat",
            "--local-only",
            "--provider",
            "deepseek",
            "--workspace",
            str(tmp_path),
            "--once",
            "bonjour",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "deepseek" in err
    assert "local-only" in err
    assert provider_calls == []
    assert network_calls == []


def test_local_only_still_allows_an_explicit_local_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    chain, model = cli._build_chain("ollama", "qwen2.5:7b")
    assert model == "qwen2.5:7b"
    assert [kind for kind, _ in chain] == ["ollama"]


def test_local_only_allows_a_configured_provider_on_a_local_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    monkeypatch.setattr(
        "uh.keys.get_provider",
        lambda kind: (
            {"base_url": "http://127.0.0.1:8000/v1", "model": "local"}
            if kind == "localgw"
            else None
        ),
    )
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    chain, model = cli._build_chain("localgw", "local-model")
    assert model == "local-model"
    assert [kind for kind, _ in chain] == ["localgw"]
