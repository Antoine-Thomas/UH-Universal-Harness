"""P1 : --local-only doit refuser un fournisseur distant explicite avant tout appel."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from uh import cli
from uh.providers import ProviderError


class _StubProvider:
    model = "stub:1b"
    base_url = "http://127.0.0.1:8080/v1"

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


class _RemoteEndpointStub(_StubProvider):
    base_url = "https://router.huggingface.co/v1"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("UH_ALLOW_REMOTE", "1")
    for name in (
        "UH_HUGGINGFACE_BASE_URL",
        "UH_HUGGINGFACE_API_KEY",
        "HF_TOKEN",
        "HUGGINGFACE_API_KEY",
        "UH_OLLAMA_URL",
    ):
        monkeypatch.delenv(name, raising=False)


def _write_huggingface_keys(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "keys.toml").write_text(
        "[providers.huggingface]\n"
        'base_url = "http://127.0.0.1:8080/v1"\n'
        'model = "test-model"\n'
        'key = "test-placeholder-not-a-secret"\n',
        encoding="utf-8",
    )


def _forbid_provider(*args, **kwargs):
    raise AssertionError("_make_provider must not be called for a refused remote provider")


@pytest.mark.parametrize("provider", ["deepseek", "cloudflare", "omnirouter", "router"])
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


def test_local_only_refuses_huggingface_whose_real_endpoint_falls_back_to_router(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_huggingface_keys(tmp_path)
    monkeypatch.setattr("uh.providers.huggingface._reachable", lambda _url: False)
    network_calls: list[str] = []

    def spy_send(self, request, *args, **kwargs):
        network_calls.append(str(request.url))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "remote"}}]},
            request=request,
        )

    monkeypatch.setattr(httpx.Client, "send", spy_send)
    monkeypatch.setattr(cli, "_make_provider", _forbid_provider)

    assert cli._explicit_provider_is_local("huggingface") is False
    code = cli.main(
        [
            "chat",
            "--local-only",
            "--provider",
            "huggingface",
            "--workspace",
            str(tmp_path),
            "--once",
            "bonjour",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "huggingface" in err
    assert "local-only" in err
    assert network_calls == []


def test_local_only_allows_huggingface_only_when_local_tgi_is_reachable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_huggingface_keys(tmp_path)
    monkeypatch.setattr("uh.providers.huggingface._reachable", lambda _url: True)
    assert cli._explicit_provider_is_local("huggingface") is True
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _StubProvider())
    chain, model = cli._build_chain("huggingface", "test-model")
    assert model == "test-model"
    assert [kind for kind, _ in chain] == ["huggingface"]


def test_local_only_refuses_huggingface_when_env_base_url_is_remote(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_huggingface_keys(tmp_path)
    monkeypatch.setattr("uh.providers.huggingface._reachable", lambda _url: True)
    monkeypatch.setenv("UH_HUGGINGFACE_BASE_URL", "https://router.huggingface.co/v1")
    assert cli._explicit_provider_is_local("huggingface") is False


def test_local_only_refuses_provider_resolving_to_remote_after_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_huggingface_keys(tmp_path)
    monkeypatch.setattr("uh.providers.huggingface._reachable", lambda _url: True)
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    monkeypatch.setattr(cli, "_make_provider", lambda kind, model: _RemoteEndpointStub())
    with pytest.raises(ProviderError, match="local-only"):
        cli._build_chain("huggingface", "test-model")


def test_local_only_refuses_ollama_pointed_at_a_remote_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("UH_OLLAMA_URL", "https://api.deepseek.com")
    monkeypatch.setattr(cli, "_make_provider", _forbid_provider)
    code = cli.main(
        [
            "chat",
            "--local-only",
            "--provider",
            "ollama",
            "--workspace",
            str(tmp_path),
            "--once",
            "bonjour",
        ]
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "ollama" in err
    assert "local-only" in err
