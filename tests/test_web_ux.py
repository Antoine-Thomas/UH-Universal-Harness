"""UX of the Connexions panel and the development loop.

These tests read the interface files the way the browser does - they are the only
artifact a unit test can hold - and the factory the reloader uses. The live proof
(clicking the button in a real window) is a CDP run, not a test.
"""

from __future__ import annotations

import re
from pathlib import Path

from _static_source import script_text

ROOT = Path(__file__).resolve().parents[1]
APP_JS = script_text()


def test_each_remote_server_has_its_own_test_button() -> None:
    start = APP_JS.index("function mcpServerRow(")
    body = APP_JS[start : start + 2600]
    assert '"Tester la connexion"' in body
    assert "api(`/api/mcp/${encodeURIComponent(server.name)}/test`" in body
    assert "duration_ms" in body, "the answer must show how long it took"


def test_a_server_is_tested_before_it_is_saved() -> None:
    start = APP_JS.index("function mcpConnectModal(")
    end = APP_JS.index("async function loadConnections(")
    popup = APP_JS[start:end]
    # "Enregistrer" starts disabled and only the probe re-enables it.
    assert "save.disabled = true;" in popup
    assert 'api("/api/mcp/probe"' in popup, "the popup tests the candidate first"
    assert "save.disabled = false;" in popup
    # Any edit after a successful test invalidates it again.
    assert "const invalidate = () => {" in popup
    assert popup.count("save.disabled = true;") >= 2, "disabled at start and after any edit"
    # The save goes through the two existing routes, never through a new one.
    assert 'api("/api/mcp/custom"' in popup
    assert 'api("/api/mcp/http"' in popup
    # One door: the only click handler that opens the popup lives in the
    # Connexions section (mcpSection), not in the Data tab.
    assert APP_JS.count("mcpConnectModal()") == 1
    call_site = APP_JS.index("() => mcpConnectModal()")
    section = APP_JS.index("function mcpSection(")
    assert call_site > section and call_site - section < 1500, "the button belongs to Connexions"
    assert 'api("/api/mcp/import"' in popup
    assert ".json,.yaml,.yml" in popup


def test_the_states_are_spelled_for_a_person() -> None:
    for state, label in (
        ("auth", "jeton refusé"),
        ("unreachable", "injoignable"),
        ("incompatible", "protocole incompatible"),
        ("connected", "connecté"),
        ("configured", "configuré"),
    ):
        assert f'{state}: "{label}"' in APP_JS
    # A code alone is not an explanation: the advice rides with the state.
    assert "result.advice" in APP_JS


def test_a_remote_call_is_asked_before_it_runs() -> None:
    start = APP_JS.index("function approvalCard(")
    body = APP_JS[start : start + 2500]
    assert '"Autoriser"' in body and '"Refuser"' in body
    assert "/api/mcp/approvals/" in body
    assert 'event === "approval"' in APP_JS


def test_the_first_launch_offers_the_link_not_a_command() -> None:
    start = APP_JS.index("function firstRunHint(")
    body = APP_JS[start : start + 1600]
    assert '"/?panel=conn"' in body
    assert '"/?panel=local"' in body
    assert first_call_present(), "the hint must actually be shown"


def test_the_first_launch_is_a_banner_not_a_wall() -> None:
    """Opening the cockpit must never wait for a provider choice."""
    assert "maybeOpenSetup" not in APP_JS, "the blocking setup modal is gone"
    start = APP_JS.index("async function showSetupBanner(")
    body = APP_JS[start : start + 2500]
    assert "banner.hidden = false" in body
    assert "modal-backdrop" not in body, "a banner is not a modal"
    assert "localStorage.setItem(SETUP_DISMISSED" in body, "« Plus tard » is remembered"
    boot = APP_JS[APP_JS.index("async function boot(") :][:6000]
    assert "showSetupBanner()" in boot
    html = (ROOT / "uh" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="setup-banner"' in html


def test_the_tabs_separate_keys_local_ai_and_connections() -> None:
    html = (ROOT / "uh" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    # P3-16b: five groups by usage - Projets | Decision | Outils & Connexions |
    # Cerveau & Memoire | Modeles & Fournisseurs - and the sections live inside them.
    groups = [
        ("group-projects", "Projets"),
        ("group-decision", "Décision"),
        ("group-tools", "Outils &amp; Connexions"),
        ("group-brain", "Cerveau &amp; Mémoire"),
        ("group-models", "Modèles &amp; Fournisseurs"),
    ]
    positions = []
    for identifier, label in groups:
        assert f'id="{identifier}"' in html, f"groupe manquant : {identifier}"
        assert f">{label}</button>" in html, f"libellé attendu : {label}"
        positions.append(html.index(f'id="{identifier}"'))
    assert positions == sorted(positions), "l'ordre des groupes est celui du strip"
    # Each section is declared once, in the pool that showPanelTab fills.
    pool = html[html.index('id="panel-pool"') : html.index('id="panel-subtabs"')]
    for leaf in (
        "projects",
        "files",
        "decision",
        "role",
        "tools",
        "conn",
        "uhb",
        "infra",
        "tasks",
        "extensions",
        "memory",
        "telemetry",
        "data",
        "keys",
        "models",
        "local",
        "voice",
    ):
        assert f'id="tab-{leaf}"' in pool, f"section {leaf} absente du réservoir"
    assert html.index('id="panel-subtabs"') > html.index('id="panel-pool"')
    # The groups a section belongs to are declared in the script, and every section
    # of the strip is in exactly one group.
    script = APP_JS[APP_JS.index("const TAB_GROUPS = {") :]
    script = script[: script.index("};")]
    for group in ("projects", "decision", "tools", "brain", "models"):
        assert f"{group}: {{" in script, f"groupe {group} absent de TAB_GROUPS"
    assert 'leaves: ["projects", "files"]' in script
    assert 'leaves: ["decision", "role"]' in script
    assert 'leaves: ["tools", "conn", "midi", "uhb", "infra", "tasks", "extensions"]' in script, (
        "le MIDI vit avec les Connexions et les Extensions (lot 4)"
    )
    assert 'leaves: ["memory", "telemetry", "data"]' in script
    # La voix vit avec les modèles : c'est la même question (quel moteur, sur
    # quelle machine), et le panneau Voix y répond.
    # G19 ajoute « Machine » à ce groupe : le profil vient d'UHB et se lit là.
    assert 'leaves: ["keys", "models", "local", "voice", "machine"]' in script
    # The memory graph belongs to the brain, not to the UHB panel.
    memory_view = html[html.index('id="memory-view"') :]
    assert 'id="memory-graph"' in memory_view[:400], "le graphe est dans Cerveau & Mémoire"
    assert "Fournisseurs</button>" in html
    assert "IA locale</button>" in html
    # One tab for the keys and the gateways: "Providers" was the same subject
    # twice, and a tab nobody can name is a tab nobody opens.
    assert 'id="tab-providers"' not in html
    assert 'id="providers-view"' not in html
    assert 'id="providers-list"' in html and html.index('id="keys-view"') < html.index(
        'id="providers-list"'
    )
    assert 'providers: "keys"' in APP_JS, "an old ?panel=providers link still lands"
    assert 'id="local-view"' in html and 'id="local-panel"' in html
    assert '"local"' in APP_JS.split("const PANEL_TABS = new Set([")[1].split("])")[0]
    assert 'showPanelTab("local")' in APP_JS
    assert "loadLocalPanel().catch" in APP_JS


def test_the_local_ai_panel_installs_nothing_behind_your_back() -> None:
    constants = APP_JS[APP_JS.index("const OLLAMA_DOWNLOAD") :][:400]
    assert "https://ollama.com/download" in constants
    assert "huggingface.co/docs/text-generation-inference" in constants
    helper = APP_JS[APP_JS.index("function localLink(") :][:600]
    assert "noopener noreferrer" in helper, "an external link opens in a new tab, safely"
    start = APP_JS.index("async function loadLocalPanel(")
    end = APP_JS.index("// cloud connections")
    body = APP_JS[start:end]
    assert "OLLAMA_DOWNLOAD" in body, "the guide links to the official installer"
    assert "UH n'installe pas Ollama à votre place" in body
    assert "127.0.0.1:8080" in body, "TGI local is detected, not installed"
    assert "/api/models/pull" in body
    assert 'showPanelTab("keys")' in body


def first_call_present() -> bool:
    return "if (!state.sessionId && !newest) firstRunHint();" in APP_JS


def test_the_stale_server_message_says_what_to_do() -> None:
    assert "relancez `uh web`" in APP_JS
    # And the dev loop exists, so that message is rare while working on the UI.
    dev = (ROOT / "uh" / "web" / "dev.py").read_text(encoding="utf-8")
    assert "def app()" in dev and "UH_WEB_TOKEN" in dev


def test_the_development_factory_reads_the_environment(monkeypatch) -> None:
    import pytest

    pytest.importorskip("fastapi")
    from uh.web import dev

    monkeypatch.setenv("UH_WEB_HOST", "127.0.0.1")
    monkeypatch.setenv("UH_WEB_PORT", "8799")
    monkeypatch.setenv("UH_WEB_TOKEN", "dev-token")
    monkeypatch.setenv("UH_WEB_ALLOW_TERMINAL", "1")
    monkeypatch.setenv("UH_WEB_WORKSPACE", str(ROOT))
    settings = dev.settings()
    assert settings["port"] == 8799
    assert settings["token"] == "dev-token"
    assert settings["allow_terminal"] is True
    assert str(settings["workspace"]) == str(ROOT)


def test_the_connections_tab_says_what_it_configures() -> None:
    start = APP_JS.index("async function loadConnections(")
    body = APP_JS[start : start + 1400]
    assert 'el("div", "help-card")' in body
    assert "Gérez ici toutes vos connexions externes" in body
    assert "Positron, VS Code" in body
    assert "stockages cloud" in body
    assert "« Fournisseurs »" in body and "« IA locale »" in body


def test_the_model_menu_carries_the_provider_and_a_badge() -> None:
    """The same id can exist on two providers: the menu says which one, and how."""
    start = APP_JS.index("async function loadModels(")
    # Bounded by the next top-level function, not by a character count: the menu
    # gained a tools badge and a fixed window then cut the assertions off.
    following = re.search(r"\n(?:async )?function ", APP_JS[start + 1 :])
    end = start + 1 + following.start() if following else len(APP_JS)
    body = APP_JS[start:end]
    assert '"optgroup"' in body, "local and API entries are grouped"
    assert "providerLabel(" in body
    assert "💻" in body and "☁️" in body, "local vs API, without reading the URL"
    assert "const payload = { provider, model };" in body
    assert 'api("/api/model"' in body
    # A refused switch puts the selector back: nothing changed server-side.
    assert "select.value = `${current.provider}/${current.id}`" in body
    assert 'id="model-note"' in (ROOT / "uh" / "web" / "static" / "index.html").read_text(
        encoding="utf-8"
    )


def test_every_provider_card_can_be_cloned() -> None:
    start = APP_JS.index("function providerCard(")
    body = APP_JS[start : start + 3000]
    assert '"Cloner"' in body
    assert "/clone" in body
    assert "window.prompt" in body, "the new name is the user's, not a random uuid"


def test_the_telemetry_panel_shows_the_evaluation_table() -> None:
    start = APP_JS.index("function renderTelemetry(")
    body = APP_JS[start : start + 4200]
    assert "Évaluation des modèles" in body
    assert "telem-table" in body
    assert "tokens_per_s" in body and "tool_calls" in body


def test_the_local_models_have_no_second_button() -> None:
    """The row is the action; "Utiliser" was a third way to say the same thing."""
    start = APP_JS.index('const list = el("div", "local-models");')
    body = APP_JS[start : start + 2400]
    assert '"Utiliser"' not in body.replace("Utiliser ${name}", "")
    assert "local-model-pick" in body
    assert 'provider: "ollama", model: name' in body
    # An Ollama 500 becomes a sentence a person can act on.
    assert "non chargé" in body
    assert "VRAM" in body


def test_data_no_longer_offers_a_connection() -> None:
    # One button, in the Connexions section, and no second copy anywhere: the
    # empty-list hint mentions it, the Data tab builds none.
    assert APP_JS.count('"+ Connecter un MCP"') == 1
    assert 'el("button", "data-button primary", "+ Connecter un MCP")' in APP_JS
    # Data still holds the local maintenance.
    assert 'dataSection("Sauvegarde"' in APP_JS
    assert 'dataSection("Skills"' in APP_JS
    assert 'el("div", "tool-name", "Réparer UH")' in APP_JS


def test_the_model_menu_separates_api_from_local() -> None:
    """Two categories, cloud first, local by weight: a flat list hid the difference.

    The user reported "listes à plat, pas de groupement, pas de badge": this pins
    the two optgroups, the provider name next to an API id, and the size next to a
    local one (which is also the sort key).
    """
    start = APP_JS.index("async function loadModels(")
    following = re.search(r"\n(?:async )?function ", APP_JS[start + 1 :])
    body = APP_JS[start : start + 1 + following.start()] if following else APP_JS[start:]

    assert '["API (cloud)", apiChoices]' in body, "cloud models are their own group, first"
    # Le groupe s'appelle « Local » depuis le 12/12 : un llama-server déclaré sur
    # une adresse de boucle locale y entre aussi, et « (Ollama) » l'en excluait par
    # la phrase alors qu'il était déjà dans la liste.
    assert '["Local", localChoices]' in body, "local models are the second group"
    assert "Number(b.size || 0) - Number(a.size || 0)" in body, "local models sort by weight"
    assert 'replace("API · ", "")' in body, "the provider is shown next to the id"
    assert "Go" in body, "a local line carries its size"


def test_the_menu_shows_both_groups_by_default() -> None:
    """A chooser that shows one option is a label with a chevron."""
    body = APP_JS.split("function modelsAdvanced() {", 1)[1].split("\n}", 1)[0]
    assert "stored === null ? true" in body, "unset means the full list"


def test_a_local_variable_never_shadows_the_fetch_helper() -> None:
    """`const api = ...` inside a function broke the whole page at boot.

    The TDZ error ("Cannot access 'api' before initialization") is caught here
    because a live click is too late: any local binding named `api` shadows the
    module's fetch helper for every call in that scope.
    """
    start = APP_JS.index("async function loadModels(")
    following = re.search(r"\n(?:async )?function ", APP_JS[start + 1 :])
    body = APP_JS[start : start + 1 + following.start()] if following else APP_JS[start:]

    assert "const api =" not in body and "let api =" not in body, "shadowing api() breaks boot"
    assert "const apiChoices =" in body
