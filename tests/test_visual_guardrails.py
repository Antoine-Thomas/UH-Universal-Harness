"""Lot A du Volet 8 — le garde-fou visuel, et les erreurs de protocole.

Mesuré le 02/12 sur un tour réel : « dessine moi un chien » a reçu tout le catalogue
(le drapeau ``UH_INTENT_ROUTING`` était absent), a appelé `execute_code`, a dessiné
un chien en ``matplotlib.patches`` — pendant qu'un message système disait « aucune
capacité de génération installée ». Deux corrections, et leurs contre-épreuves :

* une demande de **fabrication** d'image retire du tour les outils qui pourraient y
  répondre, que le drapeau du routeur soit posé ou non — et « fais un graphique »
  garde `execute_code` ;
* un appel que le fournisseur n'a pas su envoyer (``malformed_tool_call``) ou qui ne
  désigne aucun outil déclaré est une **erreur de protocole** typée, pas un refus de
  permission.

Les deux premiers tests passent par ``POST /api/sessions/{id}/chat`` : ce qui est
asséré est la liste d'outils que le modèle a réellement reçue, jamais une fonction
interne — c'est `request.tools` qui décidait du dessin, pas la prose du prompt.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import httpx  # noqa: E402

from uh import agent  # noqa: E402
from uh.web.app import create_app  # noqa: E402
from uh.web.sse import parse_frames  # noqa: E402

TOKEN = "test-token-visual-guardrails"
BASE = "http://127.0.0.1:8766"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

EXECUTE = (
    "execute_code",
    "Run Python and return its output; save a .png for a chart, a plot or a diagram.",
)
IMAGE_SEARCH = ("web_image_search", "Search existing images with their licence and author.")
READ_FILE = ("read_file", "Read a file from the workspace.")


class CatalogueToolset:
    """Un toolset minimal : un nom, des specs, et un `call` qui se souvient."""

    def __init__(self, name: str, entries: list[tuple[str, str]]) -> None:
        self.name = name
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": tool,
                    "description": description,
                    "parameters": {"type": "object", "properties": {}},
                },
            }
            for tool, description in entries
        ]
        self.calls: list[str] = []

    def call(self, name: str, args: dict) -> dict:
        self.calls.append(name)
        return {"ok": True}


class RecordingProvider:
    """Répond une phrase et retient les outils qu'on lui a montrés."""

    model = "stub:1b"

    def __init__(self) -> None:
        self.offered: list[list[str]] = []
        #: Le prompt exact que le modèle a reçu : ce que le garde-fou doit lui dire.
        self.messages: list[list[dict]] = []
        self.calls = 0

    def chat(self, messages, tools, *, on_token=None):
        self.calls += 1
        self.offered.append([spec["function"]["name"] for spec in tools])
        self.messages.append([dict(message) for message in messages])
        return {"role": "assistant", "content": "je ne fabrique pas d'image"}


@pytest.fixture(autouse=True)
def _journal_in_the_test_home() -> object:
    """Le journal du tour cache son handler : chaque test a son propre UH_HOME.

    Sans cette remise à zéro, `turn_offer` s'écrit dans le fichier du test
    précédent (dossier supprimé), et une assertion sur le journal mesure le vide.
    """
    from uh import turnlog

    turnlog.reset_for_tests()
    yield
    turnlog.reset_for_tests()


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: object):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("UH_HOME", str(home))
    # Le défaut de l'installation de l'opérateur : le routeur est éteint. C'est
    # précisément dans cet état que le chien matplotlib a été dessiné.
    monkeypatch.delenv("UH_INTENT_ROUTING", raising=False)
    monkeypatch.delenv("UH_UHB_EXECUTE", raising=False)

    catalogue = {
        "uhb": CatalogueToolset("uhb", [EXECUTE]),
        "web_search": CatalogueToolset("web_search", [IMAGE_SEARCH]),
        "file": CatalogueToolset("file", [READ_FILE]),
    }

    def build(workspace, *, notify=None, read_roots=None):
        return dict(catalogue)

    from uh.web import app as app_module

    monkeypatch.setattr(app_module, "build_toolsets", build)
    return create_app(
        token=TOKEN,
        port=8766,
        workspace=tmp_path,
        provider_factory=lambda kind, model: provider,
        kind="stub",
        model="stub:1b",
    )


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE)


def _turn(app, message: str) -> list[tuple[str, dict]]:
    """Un tour complet par la vraie route du chat, et les frames SSE qui en sortent."""

    async def scenario():
        async with _client(app) as http:
            created = (await http.post("/api/sessions", json={"title": "t"}, headers=AUTH)).json()
            session_id = created["session"]["id"]
            reply = await http.post(
                f"/api/sessions/{session_id}/chat", json={"message": message}, headers=AUTH
            )
            assert reply.status_code == 200
            return parse_frames(reply.text)

    return asyncio.run(scenario())


# --------------------------------------------------------------------------- #
# A1/A2 — la demande de dessin ne reçoit aucun outil capable de dessiner
# --------------------------------------------------------------------------- #
def test_a_drawing_request_offers_no_tool_that_can_draw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = RecordingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    frames = _turn(app, "dessine-moi un chien précis et réaliste")

    offered = provider.offered[0]
    assert "execute_code" not in offered, "matplotlib ne doit plus être la réponse à un dessin"
    assert "web_image_search" not in offered, "une photo ne remplace pas la fabrication demandée"
    assert "read_file" in offered, "on ne désarme pas le reste du chat pour autant"

    notices = [data.get("message", "") for event, data in frames if event == "notice"]
    assert any("aucune capacité de génération" in text for text in notices), notices


def test_the_withheld_names_reach_the_turn_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """« withheld » doit dire QUOI : un journal qui compte sans nommer ne se relit pas."""
    provider = RecordingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    _turn(app, "dessine un chat")

    logged = tmp_path / "home" / "uh-web.log"
    text = logged.read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if "turn_offer" in line)
    assert "withheld=" in line
    assert "execute_code" in line and "web_image_search" in line


def test_a_chart_request_keeps_the_code_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contre-épreuve : le garde-fou est étroit, il ne coupe pas les graphiques."""
    provider = RecordingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    _turn(app, "fais un graphique des ventes")

    assert "execute_code" in provider.offered[0]


def test_the_prompt_words_alone_do_not_hide_a_real_photo_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """« trouve une photo » n'est pas une fabrication : la recherche reste offerte."""
    provider = RecordingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    _turn(app, "trouve une photo de chien")

    assert "web_image_search" in provider.offered[0]


class InsistingProvider:
    """Appelle `execute_code` malgré le retrait : le refus doit nommer la vraie cause."""

    model = "stub:1b"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages, tools, *, on_token=None):
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_draw",
                        "type": "function",
                        "function": {
                            "name": "execute_code",
                            "arguments": json.dumps({"code": "import matplotlib"}),
                        },
                    }
                ],
            }
        return {"role": "assistant", "content": "je ne peux pas dessiner"}


def test_a_model_that_insists_gets_the_real_cause_not_the_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le refus typé doit dire « pas de générateur », pas « relance avec un drapeau ».

    Sans cette explication, un modèle qui appelle `execute_code` quand même lisait
    `execute_code_not_exposed` — et l'opérateur partait chercher `UH_UHB_EXECUTE`
    alors que l'outil est publié : c'est la demande de dessin qui l'a écarté.
    """
    provider = InsistingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    frames = _turn(app, "dessine un chien")

    results = [data for event, data in frames if event == "tool_result"]
    assert results, frames
    payload = json.loads(results[0]["content"])
    assert payload["type"] == "forbidden"
    assert payload["reason"] == "image_creation_withheld"
    assert "UH_UHB_EXECUTE" not in payload["error"], "la cause est la génération, pas le drapeau"


# --------------------------------------------------------------------------- #
# A3 — les erreurs de protocole du fournisseur
# --------------------------------------------------------------------------- #
class ScriptedProvider:
    """Rend ses réponses dans l'ordre, puis répète la dernière."""

    model = "stub:1b"

    def __init__(self, replies: list[dict]) -> None:
        self.replies = replies
        self.calls = 0

    def chat(self, messages, tools, *, on_token=None):
        self.calls += 1
        return self.replies[min(self.calls - 1, len(self.replies) - 1)]


def _sentinel_call(identifier: str = "call_m") -> dict:
    """Le message 925 de la session du 02/12, tel qu'il est arrivé."""
    return {
        "id": identifier,
        "type": "function",
        "function": {
            "name": "malformed_tool_call",
            "arguments": json.dumps(
                {
                    "error": "MALFORMED_FUNCTION_CALL",
                    "message": (
                        "Malformed function call: Failed to parse function call: "
                        "Function call is empty - no input to parse."
                    ),
                }
            ),
        },
    }


def _call(name: str, arguments: dict, identifier: str = "call_1") -> dict:
    return {
        "id": identifier,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def test_a_provider_sentinel_is_a_protocol_error_not_a_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Le fournisseur n'a pas su envoyer son appel : rien n'est exécuté, et on le dit."""
    toolset = CatalogueToolset("uhb", [EXECUTE])
    provider = ScriptedProvider(
        [
            {"role": "assistant", "content": "", "tool_calls": [_sentinel_call()]},
            {"role": "assistant", "content": "réponse finale"},
        ]
    )
    notices: list[str] = []

    history = agent.run_turn(
        [{"role": "user", "content": "dessine un chien"}],
        provider,
        {"uhb": toolset},
        on_notice=notices.append,
    )

    tools = [message for message in history if message.get("role") == "tool"]
    assert [message.get("name") for message in tools] == ["malformed_tool_call"], (
        "l'appel reçoit sa réponse (le rejeu l'exige), sous son propre nom"
    )
    payload = json.loads(tools[0]["content"])
    assert payload["type"] == "protocol_error"
    assert payload["reason"] == "upstream_malformed_call"
    assert toolset.calls == [], "rien n'a été exécuté"
    assert history[-1]["content"] == "réponse finale", (
        "le tour continue sur une erreur de protocole"
    )
    assert any("fournisseur" in text for text in notices), notices


def test_a_sentinel_never_spends_the_refusal_budget() -> None:
    """Un refus de permission et une panne de fournisseur n'ont pas le même compteur."""
    toolset = CatalogueToolset("uhb", [EXECUTE])
    sentinel = {"role": "assistant", "content": "", "tool_calls": [_sentinel_call()]}
    provider = ScriptedProvider([sentinel, sentinel, sentinel])
    notices: list[str] = []

    history = agent.run_turn(
        [{"role": "user", "content": "dessine un chien"}],
        provider,
        {"uhb": toolset},
        on_notice=notices.append,
    )

    assert provider.calls == agent._PROTOCOL_LIMIT, "le tour s'arrête sur son propre budget"
    assert "tour arrêté" in notices[-1]
    assert not any("refusé" in text for text in notices), "ce n'est pas un refus"
    assert [message.get("name") for message in history if message.get("role") == "tool"] == [
        "malformed_tool_call"
    ] * agent._PROTOCOL_LIMIT


def test_a_name_this_request_never_declared_is_refused_with_its_own_reason() -> None:
    toolset = CatalogueToolset("uhb", [EXECUTE])
    provider = ScriptedProvider(
        [
            {"role": "assistant", "content": "", "tool_calls": [_call("totally_unknown", {})]},
            {"role": "assistant", "content": "ok"},
        ]
    )
    notices: list[str] = []

    history = agent.run_turn(
        [{"role": "user", "content": "x"}], provider, {"uhb": toolset}, on_notice=notices.append
    )

    payload = json.loads(history[2]["content"])
    assert payload["type"] == "forbidden", (
        "une porte peut exister ailleurs : ce n'est pas une panne"
    )
    assert payload["reason"] == "undeclared_tool_call"
    assert toolset.calls == []
    assert history[-1]["content"] == "ok"
    assert any("undeclared_tool_call" in text for text in notices), notices


def test_a_withheld_tool_stays_a_permission_answer() -> None:
    """L'ordre des causes est une garantie : un refus du routeur reste un refus.

    Sans ce test, la nouvelle erreur de protocole pourrait avaler le refus typé
    `not_offered` que l'interface traduit par « avec tous les outils ».
    """

    def explain(name: str) -> dict:
        return {
            "error": f"`{name}` n'est pas offert pour ce tour",
            "type": "forbidden",
            "tool": name,
            "reason": "not_offered",
            "retry": "avec tous les outils",
        }

    message, refused = agent._execute({}, "terminal", {}, explain_missing=explain)

    payload = json.loads(message["content"])
    assert refused is True
    assert payload["type"] == "forbidden"
    assert payload["reason"] == "not_offered"


# --------------------------------------------------------------------------- #
# A4 — le modèle doit lire la vraie cause, et le vrai mode
# --------------------------------------------------------------------------- #
def test_the_turn_tells_the_model_why_the_tools_are_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sans cette phrase, le modèle comble le vide : « mode chat (lecture seule) ».

    Mesuré le 06/12 à 00:58 (``~/.uh/uh-web.log``) : le journal du tour dit
    ``mode=dev withheld=['web_image_search', 'execute_code']``, et le modèle a répondu
    « l'environnement actuel est restreint au mode chat (lecture seule) ». Le mode
    n'avait pas bougé — mais rien dans le prompt ne le disait, et le refus typé parlait
    de génération, pas du mode. Un tour qui retire des outils doit donc porter les deux
    faits : ce qui est retiré, et que le mode n'y est pour rien.
    """
    provider = RecordingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    _turn(app, "dessine-moi un chien")

    system = provider.messages[0][0]
    assert system["role"] == "system"
    text = system["content"].lower()
    assert "garde-fou" in text, "la cause est nommée, pas devinée"
    assert "execute_code" in text, "l'outil retiré est nommé"
    assert "pas une question de mode" in text
    assert "lecture seule" in text, "la phrase interdit explicitement le mensonge observé"


class _InsistingOnce:
    """Appelle `execute_code` une fois, puis répond — le cas du 06/12."""

    model = "stub:1b"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages, tools, *, on_token=None):
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_draw",
                        "type": "function",
                        "function": {
                            "name": "execute_code",
                            "arguments": json.dumps({"code": "import matplotlib"}),
                        },
                    }
                ],
            }
        return {"role": "assistant", "content": "je ne peux pas dessiner"}


def test_in_dev_the_drawing_tool_runs_instead_of_being_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Décision inversée le 12/12 au soir (GO opérateur : « le mode dev est souverain »).

    L'ancien test exigeait, en mode dev, un refus typé `image_creation_withheld`
    portant le mode. Mesure du 12/12 au soir, sur les captures de l'utilisateur : ce
    refus est exactement ce qui empêchait tout dessin par code en atelier (le modèle
    répondait « je n'ai pas la capacité de dessiner des images »). En dev, l'outil
    est offert et s'exécute ; le refus typé reste celui des modes en lecture seule
    (voir `test_a_model_that_insists_gets_the_real_cause_not_the_switch`).
    """
    from uh import config as uh_config
    from uh import console as uh_console

    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    provider = _InsistingOnce()
    toolset = CatalogueToolset("uhb", [EXECUTE])
    session = uh_console.ChatSession(
        provider_factory=lambda kind, model: provider,
        provider_kind="stub",
        chain=[("stub", provider)],
        model="stub:1b",
        toolsets={"uhb": toolset},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=False,
        store=None,
        max_iterations=4,
        mode="dev",
    )

    assert session.run_text("dessine un chien") == 0

    assert toolset.calls == ["execute_code"], "en dev, l'outil s'exécute au lieu d'être refusé"
    refusals = [
        message
        for message in session.history
        if message.get("role") == "tool"
        and isinstance(message.get("content"), str)
        and "image_creation_withheld" in message["content"]
    ]
    assert refusals == [], "aucun refus de génération ne doit arriver en mode dev"


def test_the_operator_notice_names_the_guard_and_promises_no_magic_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La notice doit nommer le garde-fou, et ne pas promettre un geste qui n'existe pas.

    « Dis + pour les rétablir » était faux : le « + » de l'interface ouvre les pièces
    jointes, et aucune phrase ne rend `execute_code` à une demande de dessin. La notice
    propose donc les deux demandes qui marchent vraiment.
    """
    provider = RecordingProvider()
    app = _app(tmp_path, monkeypatch, provider)

    frames = _turn(app, "dessine un chat")

    notices = [data.get("message", "") for event, data in frames if event == "notice"]
    text = " ".join(notices).lower()
    assert "garde-fou" in text, notices
    assert "aucune capacité de génération" in text, "le fait mesuré reste dit"
    assert "dis +" not in text, "le « + » n'ouvre pas le catalogue"
    assert "graphique" in text, "une demande qui marche est proposée"
