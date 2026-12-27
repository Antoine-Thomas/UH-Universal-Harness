"""Cockpit: the default model is a consent card, never an automatic download."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import httpx  # noqa: E402

from uh.web.app import create_app  # noqa: E402

TOKEN = "consent-token"
PORT = 8765
AUTH = {"Authorization": f"Bearer {TOKEN}"}
ROOT = Path(__file__).resolve().parents[1]


def _call(monkeypatch, tmp_path: Path, method: str, path: str, body: dict | None = None):
    import uh.ollama_spawn as ollama_spawn

    monkeypatch.setenv("UH_HOME", str(tmp_path))
    monkeypatch.setattr(
        ollama_spawn,
        "status",
        lambda: {"installed": True, "running": True, "models": []},
    )
    app = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=lambda kind, model: None,
        kind="stub",
        model="stub:1b",
    )
    transport = httpx.ASGITransport(app=app)

    async def go():
        async with httpx.AsyncClient(
            transport=transport,
            base_url=f"http://127.0.0.1:{PORT}",
            headers=AUTH,
            timeout=10.0,
        ) as http:
            return await http.request(method, path, json=body)

    return asyncio.run(go())


def test_setup_exposes_the_default_model_and_remembers_a_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first = _call(monkeypatch, tmp_path, "GET", "/api/setup")
    assert first.status_code == 200, first.text
    default = first.json()["default_model"]
    assert default["name"] == "qwen2.5:0.5b"
    assert default["size"] == "~400 Mo"
    assert default["refused"] is False
    assert default["pulling"] is False

    refused = _call(monkeypatch, tmp_path, "POST", "/api/setup/default-model/refused", {})
    assert refused.status_code == 200, refused.text
    assert refused.json()["remembered"] is True
    assert (tmp_path / "onboarding.json").is_file()

    second = _call(monkeypatch, tmp_path, "GET", "/api/setup")
    assert second.json()["default_model"]["refused"] is True


def test_models_payload_carries_download_progress_and_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uh.providers.ollama as ollama

    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: [])
    answer = _call(monkeypatch, tmp_path, "GET", "/api/models")
    assert answer.status_code == 200, answer.text
    payload = answer.json()
    assert "pull_progress" in payload and "pull_errors" in payload


def test_models_pull_requires_an_explicit_consent_true(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for body in (
        {"name": "qwen2.5:0.5b"},
        {"name": "qwen2.5:0.5b", "consent": False},
        {"name": "qwen2.5:0.5b", "consent": "true"},
    ):
        answer = _call(monkeypatch, tmp_path, "POST", "/api/models/pull", body)
        assert answer.status_code == 403, (body, answer.text)
        assert "consentement explicite" in answer.text


def test_models_pull_accepts_consent_true_as_the_explicit_click(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uh.providers.ollama as ollama

    calls: list[str] = []
    monkeypatch.setattr(ollama, "pull_model", lambda name, on_event=None: calls.append(name))
    answer = _call(
        monkeypatch, tmp_path, "POST", "/api/models/pull", {"name": "qwen2.5:0.5b", "consent": True}
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["started"] is True
    deadline = 0
    while not calls and deadline < 3000:
        import time

        time.sleep(0.02)
        deadline += 20
    assert calls == ["qwen2.5:0.5b"]


def test_the_local_panel_renders_a_consent_card_without_auto_download() -> None:
    app_js = (ROOT / "uh" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'card.dataset.consent = "default-model"' in app_js
    assert "Télécharger un modèle local ?" in app_js
    assert "Rien n'est téléchargé avant votre clic." in app_js
    assert "/api/setup/default-model/refused" in app_js
    assert "Pas maintenant" in app_js
    assert "pull_progress" in app_js and "pull_errors" in app_js
    show_at = app_js.index("const showProgress = (state) => {")
    error_at = app_js.index("if (error) {", show_at)
    block = app_js[error_at : app_js.index("if ((state.pulling", error_at)]
    assert "pull.disabled = false" in block
    assert "pull.textContent = `Télécharger ${SMALL_LOCAL_MODEL} (${modelSize})`;" in block


def test_refusal_write_failure_is_reported_without_claiming_it_was_remembered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uh.onboarding as onboarding

    def broken_refusal() -> Path:
        raise OSError("disque en lecture seule")

    monkeypatch.setattr(onboarding, "remember_default_model_refusal", broken_refusal)
    answer = _call(monkeypatch, tmp_path, "POST", "/api/setup/default-model/refused", {})
    assert answer.status_code == 200, answer.text
    payload = answer.json()
    assert payload["remembered"] is False and "disque en lecture seule" in payload["error"]
    state = _call(monkeypatch, tmp_path, "GET", "/api/setup")
    assert state.json()["default_model"]["refused"] is False


def test_models_pull_exposes_real_progress_then_the_provider_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import asyncio

    import uh.ollama_spawn as ollama_spawn
    import uh.providers.ollama as ollama
    from uh.providers import ProviderError

    monkeypatch.setenv("UH_HOME", str(tmp_path))
    monkeypatch.setattr(
        ollama_spawn,
        "status",
        lambda: {"installed": True, "running": True, "models": []},
    )

    def fake_pull(name: str, on_event=None) -> None:
        assert on_event is not None
        on_event({"status": "pulling", "completed": 123_000_000, "total": 400_000_000})
        raise ProviderError("boom")

    monkeypatch.setattr(ollama, "pull_model", fake_pull)
    app = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=lambda kind, model: None,
        kind="stub",
        model="stub:1b",
    )
    transport = httpx.ASGITransport(app=app)

    async def go():
        async with httpx.AsyncClient(
            transport=transport,
            base_url=f"http://127.0.0.1:{PORT}",
            headers=AUTH,
            timeout=10.0,
        ) as http:
            started = await http.post(
                "/api/models/pull",
                json={"name": "qwen2.5:0.5b", "consent": True},
            )
            assert started.status_code == 200, started.text
            payload: dict = {}
            for _ in range(250):
                payload = (await http.get("/api/models")).json()
                errors = payload.get("pull_errors", {})
                if errors.get("qwen2.5:0.5b") and "qwen2.5:0.5b" not in payload.get("pulling", []):
                    break
                await asyncio.sleep(0.02)
            assert payload["pull_errors"]["qwen2.5:0.5b"] == "boom"
            assert payload["pull_progress"]["qwen2.5:0.5b"] == {
                "status": "pulling",
                "completed": 123_000_000,
                "total": 400_000_000,
            }
            assert payload["pulling"] == []

    asyncio.run(go())
