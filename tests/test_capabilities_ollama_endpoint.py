"""The Ollama capability probe must use the same endpoint as the chat turn.

Measured defect: with ``UH_OLLAMA_URL`` pointing at an isolated Ollama and no
provider entry in ``$UH_HOME``, ``uh.capabilities._from_ollama`` fell back to
``http://127.0.0.1:11434``. The isolated UH then asked the operator's Ollama for
``/api/show`` while its chat traffic used the isolated server.
"""

from __future__ import annotations

import pytest

from uh import capabilities


class _Response:
    status_code = 200

    def json(self) -> dict:
        return {
            "capabilities": ["completion", "tools"],
            "model_info": {"qwen2.context_length": 32768},
        }


def test_ollama_show_uses_the_isolated_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    isolated = "http://127.0.0.1:65001"
    monkeypatch.setenv("UH_OLLAMA_URL", isolated)
    capabilities.clear_cache()
    seen: list[str] = []

    def fake_post(url: str, **kwargs: object) -> _Response:
        seen.append(url)
        return _Response()

    monkeypatch.setattr("uh.capabilities.httpx.post", fake_post)
    try:
        info = capabilities.describe("ollama", "qwen2.5-coder:7b")
    finally:
        capabilities.clear_cache()

    assert seen == [f"{isolated}/api/show"]
    assert info["source"] == "api"
    assert info["tools"] is True
    assert info["context"] == 32768
