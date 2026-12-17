"""The header switches a *pair*: a model id belongs to a provider.

The bug this pins: the menu only listed Ollama models, so picking DeepSeek (or a
local model while DeepSeek was active) changed the engine and not the model - the
chat went faster and dumber, or came back as a bare ``HTTP 500``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

import pytest

pytest.importorskip("fastapi")

import httpx  # noqa: E402

from uh.web.app import create_app  # noqa: E402

TOKEN = "switch-token"
PORT = 8765
AUTH = {"Authorization": f"Bearer {TOKEN}"}
LOCAL = [{"name": "lfm3:latest", "size": 1}]


@pytest.fixture()
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """A provider factory that records the pair instead of calling anything."""
    import uh.providers.ollama as ollama
    import uh.providers_admin as admin

    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: LOCAL)
    monkeypatch.setattr(
        admin,
        "read_providers",
        lambda: {"deepseek": {"keys": ["sk-test"], "model": "deepseek-flash", "base_url": ""}},
    )
    seen: list[tuple[str, str]] = []

    def factory(kind: str, model: str) -> Any:
        seen.append((kind, model))
        return None

    factory.calls = seen  # type: ignore[attr-defined]
    return seen


def call(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[tuple[str, str]],
    tmp_path: Path,
    method: str,
    path: str,
    body: Optional[dict] = None,
) -> httpx.Response:
    """One request through the real app, without a socket."""
    monkeypatch.setenv("UH_HOME", str(tmp_path))

    def factory(kind: str, model: str) -> Any:
        calls.append((kind, model))
        return None

    app = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=factory,
        kind="ollama",
        model="lfm3:latest",
    )
    transport = httpx.ASGITransport(app=app)

    async def go() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=transport,
            base_url=f"http://127.0.0.1:{PORT}",
            headers=AUTH,
            timeout=10.0,
        ) as http:
            return await http.request(method, path, json=body)

    return asyncio.run(go())


def test_the_menu_lists_api_models_with_their_provider(monkeypatch, calls, tmp_path) -> None:
    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()

    choices = payload["choices"]
    local = [row for row in choices if row["local"]]
    api = [row for row in choices if not row["local"]]
    assert {row["id"] for row in local} == {"lfm3:latest"}
    assert ("deepseek-flash", "deepseek") in {(row["id"], row["provider"]) for row in api}
    assert all(row["provider"] == "ollama" for row in local)
    # The current pair is reported as such, not inferred by the client.
    assert payload["current"]["id"] == "lfm3:latest"
    assert payload["current"]["provider"] == "ollama"


def test_a_local_model_that_cannot_call_tools_says_so(monkeypatch, calls, tmp_path) -> None:
    """The menu tells the truth about tools instead of letting the turn fail.

    Ollama answers /api/show with its capabilities; lfm3 does not list "tools",
    which is exactly the model that answers a task with a code block.
    """
    import uh.providers.ollama as ollama_mod

    monkeypatch.setattr(ollama_mod, "model_capabilities", lambda name: frozenset({"completion"}))

    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()

    local = [row for row in payload["choices"] if row["local"]]
    assert local and all(row["tools_ok"] is False for row in local)


def test_an_unknown_capability_is_not_a_warning(monkeypatch, calls, tmp_path) -> None:
    """No answer is not a "no": an old Ollama must not get its models flagged."""
    import uh.providers.ollama as ollama_mod

    monkeypatch.setattr(ollama_mod, "model_capabilities", lambda name: None)

    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()

    local = [row for row in payload["choices"] if row["local"]]
    assert local and all(row["tools_ok"] is None for row in local)


def test_a_provider_without_a_key_is_not_offered(monkeypatch, calls, tmp_path) -> None:
    import uh.providers_admin as admin

    monkeypatch.setattr(admin, "read_providers", lambda: {})
    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()

    assert all(row["local"] for row in payload["choices"]), "no key, no API entry"


def test_switching_to_deepseek_sends_both_halves(monkeypatch, calls, tmp_path) -> None:
    answer = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        {"provider": "deepseek", "model": "deepseek-v4-pro"},
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["provider"] == "deepseek"
    assert calls[-1] == ("deepseek", "deepseek-v4-pro")


def test_the_provider_is_inferred_from_the_catalogue(monkeypatch, calls, tmp_path) -> None:
    """An older client sends only the id; the catalogue names the provider."""
    answer = call(monkeypatch, calls, tmp_path, "POST", "/api/model", {"model": "deepseek-v4-pro"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["provider"] == "deepseek"
    assert calls[-1] == ("deepseek", "deepseek-v4-pro")


def test_a_local_name_never_reaches_an_api_provider(monkeypatch, calls, tmp_path) -> None:
    """The exact mismatch behind the 'HTTP 500': ollama's name sent to DeepSeek."""
    answer = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        {"provider": "deepseek", "model": "lfm3:latest"},
    )

    assert answer.status_code == 400
    detail = answer.json()["detail"]
    assert "modèle local" in detail and "ollama" in detail
    assert calls == [], "nothing was constructed from a contradictory pair"


def test_an_uninstalled_local_model_is_refused_with_a_sentence(
    monkeypatch, calls, tmp_path
) -> None:
    answer = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        {"provider": "ollama", "model": "qwen9:70b"},
    )

    assert answer.status_code == 400
    assert "n'est pas installé" in answer.json()["detail"]
    assert calls == []


def test_setup_refuses_a_model_that_is_not_installed(monkeypatch, calls, tmp_path) -> None:
    answer = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/setup",
        {"choice": "ollama", "model": "qwen9:70b"},
    )

    assert answer.status_code == 400
    assert "n'est pas installé" in answer.json()["detail"]


def test_setup_picks_a_published_model_for_a_cloud_choice(monkeypatch, calls, tmp_path) -> None:
    import uh.providers_admin as admin

    stored: list[tuple[str, str]] = []
    monkeypatch.setattr(admin, "add_key_to", lambda name, key: stored.append((name, key)) or 1)
    answer = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/setup",
        {"choice": "cloud", "provider": "deepseek", "key": "sk-x"},
    )

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["provider"] == "deepseek"
    assert body["model"] == "deepseek-flash", "a cloud choice never keeps an Ollama model"
    assert stored == [("deepseek", "sk-x")]


def test_a_catalogue_provider_is_listed_once(monkeypatch, calls, tmp_path) -> None:
    """The key of a catalogue provider lives in keys.toml: both stores see it."""
    import uh.keys as keys_mod

    monkeypatch.setattr(
        keys_mod,
        "read_providers",
        lambda: {
            "deepseek": {
                "base_url": "https://api.deepseek.com",
                "model": "deepseek-flash",
                "keys": ["sk"],
            }
        },
    )
    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()

    pairs = [(row["provider"], row["id"]) for row in payload["choices"]]
    assert len(pairs) == len(set(pairs)), f"duplicate entries: {pairs}"
    assert ("deepseek", "deepseek-flash") in pairs


def test_the_header_choice_survives_a_restart(monkeypatch, calls, tmp_path) -> None:
    """Picking deepseek-flash and restarting used to come back on lfm3: «non persisté».

    The switch is written to config.toml, so a second app built on the same home
    starts on the pair the user chose - not on the first local model it finds.
    """
    body = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        body={"provider": "deepseek", "model": "deepseek-flash"},
    ).json()

    assert body["provider"] == "deepseek"
    assert body["persisted"] is True
    config = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert 'default_provider = "deepseek"' in config
    assert 'default_model = "deepseek-flash"' in config

    # Restart: a new app on the same home reads the pair back. A cloud provider
    # only joins the chain when its key exists, so the restart needs one.
    import uh.cli as cli_mod
    import uh.keys as keys_mod
    import uh.providers.deepseek as deepseek_mod
    import uh.providers.ollama as ollama

    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: LOCAL)
    # cli imported the function by name: patching the module is not enough.
    monkeypatch.setattr(cli_mod, "list_models", lambda timeout=1.5: LOCAL)
    monkeypatch.setattr(deepseek_mod, "resolve_api_key", lambda *a, **k: "sk-test")
    monkeypatch.setattr(keys_mod, "has_key", lambda name: name == "deepseek")
    fresh = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=lambda kind, model: None,
    )
    assert fresh.state.kind == "deepseek", "the chosen provider is the default at boot"
    assert fresh.state.model == "deepseek-flash"


def test_a_refused_write_is_reported_not_hidden(monkeypatch, calls, tmp_path) -> None:
    """A config the writer cannot touch must say so, not fail the switch."""
    import uh.web.app as web_app

    def refuse(*args, **kwargs):
        raise web_app.uh_config.ConfigError("nested table")

    monkeypatch.setattr(web_app.uh_config, "write_layer", refuse)
    monkeypatch.setattr(web_app.uh_config, "write_flat_key_preserving_tables", refuse)

    body = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        body={"provider": "deepseek", "model": "deepseek-flash"},
    ).json()

    assert body["provider"] == "deepseek", "the switch still holds for this process"
    assert body["persisted"] is False, "and the browser is told it was not saved"


def test_the_choice_is_written_even_when_the_config_holds_tables(
    monkeypatch, calls, tmp_path
) -> None:
    """The real config carries [[mcp.servers]], and the flat writer refuses those.

    That refusal is why the model reset at every restart on this machine. One root
    line can be set in place, above the first table header, with the block intact.
    """
    config = tmp_path / "config.toml"
    config.write_text(
        'default_model = "lfm3:latest"\n\n[[mcp.servers]]\nname = "atelier"\n'
        'command = "npx"\nargs = ["-y", "server-filesystem"]\n',
        encoding="utf-8",
    )

    body = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        body={"provider": "deepseek", "model": "deepseek-flash"},
    ).json()

    assert body["persisted"] is True
    text = config.read_text(encoding="utf-8")
    assert "[[mcp.servers]]" in text, "the MCP block must survive the write"
    assert 'default_provider = "deepseek"' in text
    assert 'default_model = "deepseek-flash"' in text
    # A root key written below the header would belong to the table: it is above it.
    assert text.index("default_model") < text.index("[[mcp.servers]]")


def test_a_provider_on_the_loopback_is_offered_as_local(monkeypatch, calls, tmp_path) -> None:
    """Mesuré le 12/12 : qwen4 sur 127.0.0.1:8000 s'affichait « ☁️ API · qwen4 ».

    Le nom ne dit pas qui sert le modèle ; l'adresse si. Ici le serveur local
    répond (sonde simulée) : l'entrée reste proposée et marquée locale.
    """
    import uh.keys as keys
    import uh.providers_admin as admin

    monkeypatch.setattr(
        keys,
        "read_providers",
        lambda: {
            "qwen4": {
                "keys": ["x"],
                "model": "qwen4",
                "base_url": "http://127.0.0.1:8000",
            }
        },
    )
    monkeypatch.setattr(admin, "local_provider_answers", lambda url, timeout=0.5: True)

    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()
    row = next(c for c in payload["choices"] if c["provider"] == "qwen4")

    assert row["local"] is True, row


def test_an_unreachable_loopback_provider_is_hidden_from_the_menu(
    monkeypatch, calls, tmp_path
) -> None:
    """Un qwen4/vLLM déclaré mais arrêté ne doit pas être proposé (WinError 10061)."""
    import uh.keys as keys
    import uh.providers_admin as admin

    monkeypatch.setattr(
        keys,
        "read_providers",
        lambda: {
            "qwen4": {
                "keys": ["x"],
                "model": "qwen4",
                "base_url": "http://127.0.0.1:8000",
            }
        },
    )
    monkeypatch.setattr(admin, "local_provider_answers", lambda url, timeout=0.5: False)

    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()

    assert not [c for c in payload["choices"] if c["provider"] == "qwen4"]


def test_switching_to_an_unreachable_loopback_provider_is_refused(
    monkeypatch, calls, tmp_path
) -> None:
    """Même un choix forcé (localStorage, ancien onglet) ne doit pas activer qwen4 mort."""
    import uh.keys as keys
    import uh.providers_admin as admin

    monkeypatch.setattr(
        keys,
        "read_providers",
        lambda: {
            "qwen4": {
                "keys": ["x"],
                "model": "qwen4",
                "base_url": "http://127.0.0.1:8000",
            }
        },
    )
    monkeypatch.setattr(admin, "local_provider_answers", lambda url, timeout=0.5: False)
    response = call(
        monkeypatch,
        calls,
        tmp_path,
        "POST",
        "/api/model",
        body={"provider": "qwen4", "model": "qwen4"},
    )

    assert response.status_code == 400
    assert "ne répond pas" in response.json()["detail"]


def test_a_fresh_home_starts_on_an_installed_ollama_model(monkeypatch, calls, tmp_path) -> None:
    """Sans config.toml, une installation neuve démarre sur Ollama, jamais sur vLLM."""
    import uh.cli as cli_mod
    import uh.keys as keys_mod
    import uh.providers.ollama as ollama

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    models = [{"name": "qwen3:8b", "size": 5_200_000_000}]
    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: models)
    monkeypatch.setattr(cli_mod, "list_models", lambda *args, **kwargs: models)
    monkeypatch.setattr(keys_mod, "read_providers", lambda: {})

    def no_provider(kind: str, model: str) -> Any:
        return None

    fresh = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=no_provider,
    )

    assert (fresh.state.kind, fresh.state.model) == ("ollama", "qwen3:8b")


def test_a_stale_qwen4_default_falls_back_to_an_installed_ollama_model(
    monkeypatch, calls, tmp_path
) -> None:
    """Un ancien config.toml avec default_provider = qwen4 ne doit pas bloquer UH."""
    import uh.cli as cli_mod
    import uh.keys as keys_mod
    import uh.providers.ollama as ollama

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    (home / "config.toml").write_text(
        'default_provider = "qwen4"\ndefault_model = "qwen3:8b"\n', encoding="utf-8"
    )
    models = [{"name": "qwen3:8b", "size": 5_200_000_000}]
    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: models)
    monkeypatch.setattr(cli_mod, "list_models", lambda *args, **kwargs: models)
    monkeypatch.setattr(keys_mod, "read_providers", lambda: {})

    def no_provider(kind: str, model: str) -> Any:
        return None

    fresh = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=no_provider,
    )

    assert fresh.state.kind == "ollama"
    assert fresh.state.model == "qwen3:8b"


def test_a_remote_provider_stays_in_the_cloud_group(monkeypatch, calls, tmp_path) -> None:
    """Une adresse publique reste cloud : le badge local ne doit pas se généraliser."""
    import uh.keys as keys

    monkeypatch.setattr(
        keys,
        "read_providers",
        lambda: {
            "maison": {
                "keys": ["x"],
                "model": "m1",
                "base_url": "https://api.exemple.fr/v1",
            }
        },
    )

    payload = call(monkeypatch, calls, tmp_path, "GET", "/api/models").json()
    row = next(c for c in payload["choices"] if c["provider"] == "maison")

    assert row["local"] is False, row


def test_a_restart_on_a_custom_provider_answers_the_first_turn(monkeypatch, tmp_path) -> None:
    """`uh providers add` + default_provider = <nom> : au redémarrage, le premier
    message doit partir chez ce fournisseur, pas répondre 503 « no usable provider »."""
    import uh.cli as cli_mod
    import uh.keys as keys_mod
    import uh.providers.ollama as ollama

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    monkeypatch.setenv("UH_OMNIROUTER_CONFIG", str(home / "absent.env"))
    for name in ("OMNIROUTE_API_KEY", "OMNIROUTE_BASE_URL", "UH_OMNIROUTER_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli_mod, "_cloudflare_entry", lambda: None)
    monkeypatch.setattr(cli_mod, "_deepseek_entry", lambda: None)
    monkeypatch.setattr(cli_mod, "_router_entry_if_configured", lambda: None)
    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: [])
    monkeypatch.setattr(cli_mod, "list_models", lambda *args, **kwargs: [])
    keys_mod.add_provider("maison", "http://127.0.0.1:9/v1", "modele-1b", "cle-factice")
    (home / "config.toml").write_text(
        'default_provider = "maison"\ndefault_model = "modele-1b"\n', encoding="utf-8"
    )

    def no_provider(kind: str, model: str) -> Any:
        return None

    fresh = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=no_provider,
    )

    assert fresh.state.provider_error == ""
    assert (fresh.state.kind, fresh.state.model) == ("maison", "modele-1b")
    from uh.providers import is_local_provider

    kind, provider = fresh.state.fallback_chain[0]
    assert is_local_provider(kind, provider) is True, (
        "127.0.0.1 doit rester local : la garde de bascule refuse alors le cloud sans accord"
    )


def test_an_unknown_default_provider_still_fails_closed(monkeypatch, tmp_path) -> None:
    """Le correctif n'ouvre pas la porte : un fournisseur inconnu, sans aucun autre
    fournisseur utilisable, laisse le démarrage en échec fermé (503 au premier tour)."""
    import uh.cli as cli_mod
    import uh.providers.ollama as ollama

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UH_HOME", str(home))
    monkeypatch.setenv("UH_OMNIROUTER_CONFIG", str(home / "absent.env"))
    for name in ("OMNIROUTE_API_KEY", "OMNIROUTE_BASE_URL", "UH_OMNIROUTER_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli_mod, "_cloudflare_entry", lambda: None)
    monkeypatch.setattr(cli_mod, "_deepseek_entry", lambda: None)
    monkeypatch.setattr(cli_mod, "_router_entry_if_configured", lambda: None)
    monkeypatch.setattr(ollama, "list_models", lambda timeout=1.5: [])
    monkeypatch.setattr(cli_mod, "list_models", lambda *args, **kwargs: [])
    (home / "config.toml").write_text(
        'default_provider = "fantome"\ndefault_model = "x"\n', encoding="utf-8"
    )

    def no_provider(kind: str, model: str) -> Any:
        return None

    fresh = create_app(
        token=TOKEN,
        port=PORT,
        host="127.0.0.1",
        workspace=tmp_path,
        provider_factory=no_provider,
    )
    assert fresh.state.kind == ""
    assert "no usable provider" in fresh.state.provider_error

    async def scenario() -> httpx.Response:
        transport = httpx.ASGITransport(app=fresh)
        async with httpx.AsyncClient(
            transport=transport,
            base_url=f"http://127.0.0.1:{PORT}",
            headers=AUTH,
            timeout=10.0,
        ) as http:
            session_id = (await http.post("/api/sessions", json={})).json()["session"]["id"]
            return await http.post(f"/api/sessions/{session_id}/chat", json={"message": "bonjour"})

    answer = asyncio.run(scenario())
    assert answer.status_code == 503
    assert "no usable provider" in answer.text
