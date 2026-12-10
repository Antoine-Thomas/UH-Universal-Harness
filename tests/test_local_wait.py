"""IA locale utilisable — fenêtre, silence, réflexion, issue de secours.

Quatre corrections, quatre preuves. Les nombres sortent des mesures du 2026-12-09
(VRAM vidée entre chaque) : qwen3:8b à 32768 tokens charge 10,33 Go et déborde à
38,6 % sur le CPU, à 8192 il tient 6,19 Go et reste à 0 %.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from uh.providers import ollama as ollama_provider
from uh.wait_notice import WaitNotice

SHORT = [{"role": "user", "content": "Quelle heure est-il ?"}]
LONG = [{"role": "user", "content": "x" * 40000}]
THREE_IMAGES = [{"role": "user", "content": "décris ces trois images", "images": ["a", "b", "c"]}]


@pytest.fixture()
def measured(monkeypatch: pytest.MonkeyPatch):
    """Le modèle annonce 40960 de contexte, comme qwen3:8b sur cette machine."""
    monkeypatch.setattr(
        ollama_provider,
        "context_window",
        lambda model: min(max(40960, 4096), ollama_provider.NUM_CTX_CAP),
    )
    return ollama_provider


# --- B1 : la fenêtre suit le besoin --------------------------------------- #


def test_a_short_turn_keeps_a_local_model_on_the_gpu(measured) -> None:
    """Sans image et sans historique, demander 32768 met le modèle sur le CPU."""
    options = measured.chat_options({}, model="qwen3:8b", messages=SHORT)
    assert options["num_ctx"] == measured.BASE_CTX == 8192


def test_a_long_history_asks_for_the_next_step_only(measured) -> None:
    """10 000 tokens ne justifient pas 32 768 : 12 288 suffit."""
    options = measured.chat_options({}, model="qwen3:8b", messages=LONG)
    assert options["num_ctx"] == 12288


def test_three_images_still_get_the_window_the_vision_turn_needs(measured, monkeypatch) -> None:
    """Le tour à trois images est le cas qui a motivé le plafond : il le garde."""
    monkeypatch.setattr(measured, "window_fits", lambda model, window: True)
    assert measured.turn_window("qwen3:8b", THREE_IMAGES) == measured.NUM_CTX_CAP


def test_an_image_turn_that_does_not_fit_asks_the_smallest_window_that_works(
    measured, monkeypatch
) -> None:
    """Mesuré : trois 1536 px pèsent 9 641 tokens ; demander moins, c'est un 400."""
    monkeypatch.setattr(measured, "window_fits", lambda model, window: False)
    assert measured.turn_window("qwen3:8b", THREE_IMAGES) >= 9641


def test_the_tools_still_ride_along_with_the_window(measured) -> None:
    options = measured.chat_options({"temperature": 0.2}, model="qwen3:8b", messages=SHORT)
    assert options["temperature"] == 0.2 and "num_ctx" in options


# --- B2 : nommer l'attente ------------------------------------------------ #


def test_the_silence_is_named_once_per_step() -> None:
    watcher = WaitNotice(model="qwen3:8b", kind="ollama", window=8192, started=0.0)
    assert watcher.due(9.0) is None, "rien avant le premier palier"
    first = watcher.due(10.5)
    assert first and "qwen3:8b" in first and "10 s" in first
    assert "8192" in first, "la fenêtre demandée doit être dite"
    assert watcher.due(12.0) is None, "un palier ne se répète pas"
    second = watcher.due(31.0)
    assert second and "31 s" in second


def test_a_token_silences_the_watcher_again() -> None:
    watcher = WaitNotice(model="m", started=0.0)
    assert watcher.due(11.0) is not None
    watcher.token(20.0)
    assert watcher.due(25.0) is None, "le silence repart du dernier token"
    assert watcher.due(31.0) is not None


def test_the_sentence_says_it_reflects_only_when_the_provider_said_so() -> None:
    silent = WaitNotice(model="m", kind="ollama", started=0.0)
    assert "réflexion" not in (silent.due(10.0) or "")
    thinking = WaitNotice(model="m", kind="ollama", started=0.0)
    thinking.reasoning(1200)
    assert "réflexion n'est pas affichée" in (thinking.due(10.0) or "")


# --- B3 : le compteur de réflexion ---------------------------------------- #


class _ThinkingOllama(BaseHTTPRequestHandler):
    """Ollama qui réfléchit : des deltas `thinking`, puis un vrai contenu."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        """Silence."""

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for thought in ("je réfléchis", " encore", " un peu"):
            self.wfile.write(
                json.dumps({"message": {"thinking": thought}, "done": False}).encode() + b"\n"
            )
            self.wfile.flush()
        self.wfile.write(
            json.dumps({"message": {"content": "voilà"}, "done": False}).encode() + b"\n"
        )
        self.wfile.write(json.dumps({"done": True, "done_reason": "stop"}).encode() + b"\n")
        self.wfile.flush()


def test_the_reasoning_counter_never_carries_the_text() -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _ThinkingOllama)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    try:
        provider = ollama_provider.OllamaProvider(
            model="qwen3:8b", base_url_override=f"http://{host}:{port}"
        )
        counts: list[int] = []
        provider.on_reasoning = counts.append
        seen: list[str] = []
        answer = provider.chat(SHORT, [], on_token=seen.append)

        assert counts and counts == sorted(counts), "le compteur doit avancer"
        assert "".join(seen) == "voilà", "le texte du raisonnement ne doit jamais s'afficher"
        assert answer.get("reasoning", "").startswith("je réfléchis")
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


# --- B4 : sortir par le haut ---------------------------------------------- #


def test_a_local_failure_offers_a_paid_provider_explicitly(monkeypatch) -> None:
    from uh.web import app as web_app

    monkeypatch.setattr(web_app, "deepseek_ready", lambda: True)
    offer = web_app._failover_offer("ollama")
    assert offer == {
        "provider": "deepseek",
        "model": "deepseek-flash",
        "label": "DeepSeek",
        "paid": True,
    }
    assert offer["paid"] is True, "l'utilisateur doit savoir que le clic coûte"
    assert web_app._failover_offer("deepseek") == {}, "pas d'offre pour un fournisseur déjà distant"


def test_the_page_renders_that_offer_as_a_button_that_says_paid() -> None:
    from pathlib import Path

    script = Path("uh/web/static/app.js").read_text(encoding="utf-8")
    assert "data.offer && data.offer.provider" in script
    assert "(tiers payant)" in script
    assert "Toute cette conversation sera envoyée à" in script, (
        "le clic doit dire que la conversation entière part chez un tiers"
    )
    assert 'api("/api/model"' in script, "le bouton doit basculer le couple avant de relancer"
    assert "state.lastUserText" in script, "le clic relance CE tour"


# --- Clôture : ce que la relecture a demandé de prouver ------------------- #


def test_the_tool_schemas_are_counted_in_the_window(measured) -> None:
    """Sans les outils, un tour peut demander 8192 et en envoyer 9 000.

    Ollama ne dit rien : il coupe les messages les plus anciens. Le modèle
    « oublie » alors le début de la conversation, et l'estimation était aveugle.
    """
    history = [{"role": "user", "content": "x" * 30000}]
    tools = [
        {
            "type": "function",
            "function": {
                "name": f"tool_{index}",
                "description": "d" * 200,
                "parameters": {"type": "object", "properties": {"a": {"type": "string"}}},
            },
        }
        for index in range(8)
    ]
    alone = measured.turn_tokens(history)
    with_tools = measured.turn_tokens(history, tools)
    assert with_tools > alone, "les schémas d'outils ne pèsent pas zéro"
    assert measured.turn_window("qwen3:8b", history, tools) >= with_tools


def test_a_window_too_small_is_the_truncation_that_loses_the_conversation(
    measured, monkeypatch
) -> None:
    """Le test « aiguille » : 9 625 tokens réels, 8 192 demandés -> 36 tokens lus."""
    needle = [
        {"role": "user", "content": "Le code secret du projet est ZORRO-42." + "y" * 38000},
        {"role": "assistant", "content": "Noté."},
        {"role": "user", "content": "Quel est le code secret ?"},
    ]
    needed = measured.turn_tokens(needle)
    assert needed > measured.BASE_CTX, "l'historique dépasse bien la fenêtre de base"
    assert measured.turn_window("qwen3:8b", needle) > measured.BASE_CTX


def test_a_retried_turn_does_not_store_the_question_twice(tmp_path, monkeypatch) -> None:
    """Le bouton « Essayer DeepSeek » relance un tour DÉJÀ enregistré."""
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    from test_code_nudge import ScriptedProvider

    from uh import config as uh_config
    from uh import console
    from uh.store import Store

    store = Store(tmp_path / "uh.db")
    session_id = store.create_session(title="relance")
    provider = ScriptedProvider([{"role": "assistant", "content": "voilà"}])
    session = console.ChatSession(
        provider_factory=lambda kind, model: provider,
        provider_kind="stub",
        chain=[("stub", provider)],
        model="stub:1b",
        toolsets={},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=False,
        store=store,
        max_iterations=2,
        session_id=session_id,
    )
    session.history.append({"role": "user", "content": "quelle date ?"})
    store.append_message(session.session_id, {"role": "user", "content": "quelle date ?"})

    session.run_text("quelle date ?", append_user=False)

    stored = store.get_messages(session.session_id)
    asked = [m for m in stored if m.get("role") == "user"]
    assert len(asked) == 1, f"la question est enregistrée {len(asked)} fois"


def test_a_turn_stopped_by_the_user_offers_nothing(monkeypatch) -> None:
    """Arrêter n'est pas échouer : proposer un fournisseur payant serait une relance."""
    from uh.web import app as web_app

    monkeypatch.setattr(web_app, "deepseek_ready", lambda: True)
    _error_offer = web_app._error_offer

    assert _error_offer("ollama", "stopped") == {}
    assert _error_offer("ollama", "Stopped") == {}
    assert _error_offer("ollama", "Ollama HTTP 500") != {}


def test_the_offer_says_the_whole_conversation_leaves_the_machine() -> None:
    from pathlib import Path

    script = Path("uh/web/static/app.js").read_text(encoding="utf-8")
    assert "(tiers payant)" in script
    assert "Toute cette conversation sera envoyée à" in script
    assert "retry: Boolean(options.retry)" in script, "la relance ne doit pas dupliquer"


def test_the_wait_notice_never_reaches_the_store_or_the_model() -> None:
    """L'avis est une phrase d'interface : ni dans l'historique, ni chez le modèle."""
    from pathlib import Path

    console_source = Path("uh/console.py").read_text(encoding="utf-8")
    start = console_source.index("    def _notice(self, text: str) -> None:")
    body = console_source[start : start + 600]
    assert "history" not in body and "_persist" not in body, "un avis entre dans le thread"

    app_source = Path("uh/web/app.py").read_text(encoding="utf-8")
    start = app_source.index("def watch_silence")
    rest = app_source[start:]
    end = rest.index("def work()") if "def work()" in rest else 400
    watch = rest[:end]
    assert 'emit({"type": "notice"' in watch
    assert "append_message" not in watch and "store" not in watch


# --- Clôture finale : l'avis de bascule, le drapeau cru, la clé absente --- #


def test_switching_provider_says_it_once_in_the_thread() -> None:
    """La bascule vaut pour toute la suite : l'écran le dit, une fois."""
    from pathlib import Path

    script = Path("uh/web/static/app.js").read_text(encoding="utf-8")
    assert "Cette conversation continue maintenant sur" in script
    assert "(tiers payant)" in script
    assert "utilise le sélecteur du haut" in script
    # Interface seule : le texte ne part jamais dans le corps du tour.
    assert "continue maintenant sur" not in script.split("body: JSON.stringify({", 1)[1][:2000]


def test_the_retry_flag_is_only_believed_when_the_store_confirms_it(tmp_path) -> None:
    """Un drapeau du client ne fait pas foi : le store doit dire oui."""
    from uh.store import Store
    from uh.web.app import _retry_allowed

    store = Store(tmp_path / "uh.db")
    session_id = store.create_session(title="retry")
    assert _retry_allowed(store, session_id, "quelle date ?") is False, "store vide"

    store.append_message(session_id, {"role": "user", "content": "quelle date ?"})
    assert _retry_allowed(store, session_id, "quelle date ?") is True
    assert _retry_allowed(store, session_id, "autre question") is False, "texte différent"

    store.append_message(session_id, {"role": "assistant", "content": "voilà"})
    assert _retry_allowed(store, session_id, "quelle date ?") is False, (
        "une réponse suit : le tour n'est plus une relance"
    )
    assert _retry_allowed(None, session_id, "quelle date ?") is False


def test_the_offer_disappears_when_no_deepseek_key_is_configured(monkeypatch) -> None:
    """Sans clé, le bouton ne mène qu'à une erreur : il ne doit pas exister."""
    from uh.web import app as web_app

    monkeypatch.setattr(web_app, "deepseek_ready", lambda: False)
    assert web_app._failover_offer("ollama") == {}
    assert web_app._error_offer("ollama", "Ollama HTTP 500") == {}

    monkeypatch.setattr(web_app, "deepseek_ready", lambda: True)
    assert web_app._failover_offer("ollama")["provider"] == "deepseek"


def test_the_missing_key_is_named_in_the_error() -> None:
    """Quand la bascule est impossible, l'erreur dit quel réglage manque."""
    from uh.web.app import MISSING_KEY_NOTE

    assert "clé DeepSeek" in MISSING_KEY_NOTE
    assert "Fournisseurs" in MISSING_KEY_NOTE
    assert "UH_DEEPSEEK" not in MISSING_KEY_NOTE and "sk-" not in MISSING_KEY_NOTE, (
        "aucun nom de variable ni fragment de clé à l'écran"
    )
