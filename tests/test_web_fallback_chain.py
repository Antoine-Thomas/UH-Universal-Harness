"""`uh web` walks the same fallback chain as `uh chat`.

Ollama -> Cloudflare -> DeepSeek -> OmniRouter -> Router: a network failure or a
quota moves on to the next provider and says so in the transcript; a refused
credential (401/402/403) stops, because answering from another account would hide
a bad key. Providers are scripted, nothing leaves the machine.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_web import AUTH, client, make_app, run

from uh.providers import ProviderError, is_local_provider
from uh.providers.openai_compat import LOCAL_TIMEOUT, OpenAICompatProvider
from uh.web.sse import parse_frames


class Link:
    base_url = ""

    def __init__(self, answer: str | None = None, error: ProviderError | None = None) -> None:
        self.answer = answer
        self.error = error
        self.calls = 0
        self.model = "stub:1b"

    def chat(self, messages, tools, *, on_token=None):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return {"role": "assistant", "content": self.answer, "tool_calls": []}


def turn(app, text: str = "salut"):
    async def scenario():
        async with client(app) as http:
            session_id = (await http.post("/api/sessions", json={}, headers=AUTH)).json()[
                "session"
            ]["id"]
            response = await http.post(
                f"/api/sessions/{session_id}/chat", json={"message": text}, headers=AUTH
            )
            messages = (
                await http.get(f"/api/sessions/{session_id}/messages", headers=AUTH)
            ).json()["messages"]
            return parse_frames(response.text), messages

    return run(scenario())


def test_a_quota_on_the_first_provider_falls_back_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = Link(error=ProviderError("quota", status=429))
    second = Link(answer="réponse du second")
    app = make_app(tmp_path, monkeypatch, provider=first)
    app.state.fallback_chain = [("stub", first), ("deepseek", second)]

    frames, messages = turn(app)

    assert (first.calls, second.calls) == (1, 1)
    assert messages[-1]["content"] == "réponse du second"
    notices = [data for name, data in frames if name == "notice"]
    assert any("Bascule" in str(item) for item in notices), frames


def test_a_refused_credential_does_not_fall_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = Link(error=ProviderError("bad key", status=401))
    second = Link(answer="jamais")
    app = make_app(tmp_path, monkeypatch, provider=first)
    app.state.fallback_chain = [("stub", first), ("deepseek", second)]

    turn(app)

    assert second.calls == 0, "a 401 is reported, never answered by another account"


def test_a_model_chosen_for_the_conversation_stays_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = Link(error=ProviderError("quota", status=429))
    second = Link(answer="jamais")
    app = make_app(tmp_path, monkeypatch, provider=first)
    app.state.fallback_chain = [("stub", first), ("deepseek", second)]

    async def scenario():
        async with client(app) as http:
            session_id = (await http.post("/api/sessions", json={}, headers=AUTH)).json()[
                "session"
            ]["id"]
            app.state.session_models[session_id] = ("stub", "stub:1b")
            await http.post(f"/api/sessions/{session_id}/chat", json={"message": "x"}, headers=AUTH)

    run(scenario())
    assert second.calls == 0


def test_without_a_chain_the_behaviour_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    only = Link(answer="seul")
    app = make_app(tmp_path, monkeypatch, provider=only)
    assert app.state.fallback_chain == []
    _frames, messages = turn(app)
    assert messages[-1]["content"] == "seul"


# --------------------------------------------------------------------------- #
# local -> cloud: une décision de confidentialité, pas une reprise technique
# --------------------------------------------------------------------------- #
def test_a_local_failure_does_not_reach_the_cloud_without_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = Link(error=ProviderError("moteur muet", kind="transport"))
    cloud = Link(answer="jamais")
    app = make_app(tmp_path, monkeypatch, provider=local)
    app.state.kind = "ollama"
    app.state.fallback_chain = [("ollama", local), ("deepseek", cloud)]

    frames, _messages = turn(app)

    assert cloud.calls == 0, "aucune conversation ne sort de la machine sans accord"
    said = json.dumps([data for _name, data in frames], ensure_ascii=False)
    assert "n'a pas été tentée" in said
    assert "UH_ALLOW_REMOTE_FALLBACK" in said


def test_with_the_explicit_flag_the_cloud_answers_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UH_ALLOW_REMOTE_FALLBACK", "1")
    local = Link(error=ProviderError("moteur muet", kind="transport"))
    cloud = Link(answer="réponse du cloud")
    app = make_app(tmp_path, monkeypatch, provider=local)
    app.state.kind = "ollama"
    app.state.fallback_chain = [("ollama", local), ("deepseek", cloud)]

    frames, messages = turn(app)

    assert cloud.calls == 1
    assert messages[-1]["content"] == "réponse du cloud"
    notices = [data for name, data in frames if name == "notice"]
    assert any("Bascule" in str(item) for item in notices), frames


def test_a_local_provider_is_recognised_by_kind_or_by_loopback() -> None:
    class Entry:
        base_url = "http://127.0.0.1:8000/v1"

    class Remote:
        base_url = "https://api.deepseek.com"

    assert is_local_provider("ollama") is True
    assert is_local_provider("qwen4", Entry()) is True
    assert is_local_provider("deepseek", Remote()) is False


def test_a_custom_loopback_provider_failure_does_not_reach_the_cloud_without_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fournisseur personnalisé sur 127.0.0.1 : sa panne ne bascule pas en silence
    vers DeepSeek ; l'erreur dit que la bascule cloud n'a pas été tentée."""
    local = Link(error=ProviderError("moteur muet", kind="transport"))
    local.base_url = "http://127.0.0.1:8000/v1"
    cloud = Link(answer="jamais")
    cloud.base_url = "https://api.deepseek.com"
    app = make_app(tmp_path, monkeypatch, provider=local)
    app.state.kind = "maison"
    app.state.fallback_chain = [("maison", local), ("deepseek", cloud)]

    frames, _messages = turn(app)

    assert cloud.calls == 0, "aucune conversation ne sort de la machine sans accord"
    said = json.dumps([data for _name, data in frames], ensure_ascii=False)
    assert "n'a pas été tentée" in said
    assert "UH_ALLOW_REMOTE_FALLBACK" in said


def test_a_custom_loopback_provider_fallback_is_announced_when_consented(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Avec l'accord explicite, la bascule a lieu et la notice la nomme."""
    monkeypatch.setenv("UH_ALLOW_REMOTE_FALLBACK", "1")
    local = Link(error=ProviderError("moteur muet", kind="transport"))
    local.base_url = "http://127.0.0.1:8000/v1"
    cloud = Link(answer="réponse du cloud")
    cloud.base_url = "https://api.deepseek.com"
    app = make_app(tmp_path, monkeypatch, provider=local)
    app.state.kind = "maison"
    app.state.fallback_chain = [("maison", local), ("deepseek", cloud)]

    frames, messages = turn(app)

    assert cloud.calls == 1
    assert messages[-1]["content"] == "réponse du cloud"
    notices = [data for name, data in frames if name == "notice"]
    assert any("Bascule" in str(item) and "maison" in str(item) for item in notices), frames


def test_accepting_the_fallback_from_the_web_succeeds_while_allow_remote_stays_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le bouton « Autoriser la bascule cloud » suffit : allow_remote reste faux.

    Parcours réel : tour bloqué (0 appel cloud) -> PUT /api/router/settings avec
    consentement et repli seul -> même message relancé. La chaîne ne consulte que
    allow_remote_fallback : allow_remote=false ne doit pas produire une seconde
    erreur « fournisseurs distants désactivés ».
    """
    from uh import config as uh_config

    local = Link(error=ProviderError("moteur muet", kind="transport"))
    cloud = Link(answer="réponse du cloud")
    app = make_app(tmp_path, monkeypatch, provider=local)
    app.state.kind = "ollama"
    app.state.fallback_chain = [("ollama", local), ("deepseek", cloud)]
    assert uh_config.load().get("allow_remote") is False
    assert uh_config.load().get("allow_remote_fallback") is False

    async def scenario():
        async with client(app) as http:
            session_id = (await http.post("/api/sessions", json={}, headers=AUTH)).json()[
                "session"
            ]["id"]
            first = await http.post(
                f"/api/sessions/{session_id}/chat", json={"message": "salut"}, headers=AUTH
            )
            blocked_calls = cloud.calls
            put = await http.put(
                "/api/router/settings",
                json={"allow_remote": False, "allow_remote_fallback": True, "consent": True},
                headers=AUTH,
            )
            second = await http.post(
                f"/api/sessions/{session_id}/chat",
                json={"message": "salut", "retry": True},
                headers=AUTH,
            )
            messages = (
                await http.get(f"/api/sessions/{session_id}/messages", headers=AUTH)
            ).json()["messages"]
            return first, blocked_calls, put, second, messages

    first, blocked_calls, put, second, messages = run(scenario())

    first_said = json.dumps(parse_frames(first.text), ensure_ascii=False)
    assert "n'a pas été tentée" in first_said
    assert blocked_calls == 0, "rien ne part vers le cloud avant l'accord"
    assert put.status_code == 200, put.text
    assert put.json()["allow_remote"] is False, "le repli seul est accordé"
    assert put.json()["allow_remote_fallback"] is True
    assert app.state.cfg.get("allow_remote") is False
    assert app.state.cfg.get("allow_remote_fallback") is True, (
        "sans rechargement en mémoire, la relance retombe sur le même refus"
    )

    second_frames = parse_frames(second.text)
    errors = [data for name, data in second_frames if name == "error"]
    assert errors == [], f"seconde erreur au lieu de la réponse : {errors!r}"
    assert cloud.calls == 1, "la relance atteint le fournisseur cloud"
    assert messages[-1]["content"] == "réponse du cloud"
    notices = [data for name, data in second_frames if name == "notice"]
    assert any("Bascule" in str(item) for item in notices), second_frames


def test_the_local_only_kill_switch_holds_even_when_the_fallback_is_consented(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """UH_ALLOW_REMOTE=0 (--local-only) est un verrou global.

    Même avec ``allow_remote_fallback=true`` déjà écrit dans la configuration, la
    chaîne ne bascule pas vers le cloud ; et le PUT qui voudrait enregistrer
    l'accord est refusé, pour ne pas promettre un déblocage que le verrou interdit.
    """
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("UH_ALLOW_REMOTE", "0")
    from uh import config as uh_config

    uh_config.write_layer("user", "allow_remote", True)
    uh_config.write_layer("user", "allow_remote_fallback", True)
    uh_config.write_layer("user", "remote_consent", "2026-12-18T00:00:00+00:00")

    local = Link(error=ProviderError("moteur muet", kind="transport"))
    cloud = Link(answer="jamais")
    app = make_app(tmp_path, monkeypatch, provider=local)
    app.state.kind = "ollama"
    app.state.fallback_chain = [("ollama", local), ("deepseek", cloud)]
    assert app.state.cfg.get("allow_remote_fallback") is True

    async def scenario():
        async with client(app) as http:
            session_id = (await http.post("/api/sessions", json={}, headers=AUTH)).json()[
                "session"
            ]["id"]
            put = await http.put(
                "/api/router/settings",
                json={"allow_remote": True, "allow_remote_fallback": True, "consent": True},
                headers=AUTH,
            )
            response = await http.post(
                f"/api/sessions/{session_id}/chat",
                json={"message": "salut"},
                headers=AUTH,
            )
            return put, response

    put, response = run(scenario())

    assert put.status_code == 400, put.text
    assert "local-only" in put.json()["detail"]
    frames = parse_frames(response.text)
    errors = [data for name, data in frames if name == "error"]
    said = json.dumps(errors, ensure_ascii=False)
    assert "n'a pas été tentée" in said
    assert "Interrupteur global actif" in said
    assert "UH_ALLOW_REMOTE_FALLBACK=1" not in said, (
        "sous --local-only, le message ne renvoie pas vers un réglage qui ne lève pas le verrou"
    )
    assert cloud.calls == 0, "le verrou global gagne sur le consentement enregistré"

    monkeypatch.delenv("UH_ALLOW_REMOTE")
    _frames, messages = turn(app)
    assert cloud.calls == 1, "sans le verrou, le consentement déjà écrit s'applique"
    assert messages[-1]["content"] == "jamais"


def test_a_local_openai_provider_gets_a_first_token_budget_for_a_cold_model() -> None:
    local = OpenAICompatProvider(model="qwen4", base_url="http://127.0.0.1:8000/v1")
    remote = OpenAICompatProvider(model="m", base_url="https://api.openai.com/v1")

    assert local.timeout >= 300.0, "un 35B met 20-30 s à charger, 120 s ne suffit pas"
    assert local.timeout == LOCAL_TIMEOUT
    assert remote.timeout < LOCAL_TIMEOUT
