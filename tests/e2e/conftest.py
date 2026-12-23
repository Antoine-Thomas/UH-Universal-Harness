"""End-to-end harness: a real ``uh web``, a real Chromium, a throwaway UH_HOME.

Nothing here touches ``~/.uh``: every server gets its own home under ``tmp_path``,
its own free port, and ``--no-uhb``. The tests stop at what the UI and the server
do between them - they never ask a model for an answer, so no key, no GPU and no
network are involved.

Playwright is a TEST dependency only; it is imported lazily so a checkout without
it still runs the rest of the suite.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import httpx
import pytest

from .enter_probe import PROBE_INIT, TAIL
from .fake_openai import FAKE_KEY
from .page_guard import guard_context

ROOT = Path(__file__).resolve().parents[2]
#: Which interpreter runs `uh web`, and from where. Default: this checkout's venv,
#: started inside the checkout (an editable install). A release check points them at
#: a fresh venv and a neutral folder, so the wheel - not the checkout - is under test:
#:   UH_E2E_PYTHON=/tmp/v/bin/python UH_E2E_CWD=/tmp pytest -m e2e
_CANDIDATES = [
    Path(os.environ["UH_E2E_PYTHON"]) if os.environ.get("UH_E2E_PYTHON") else None,
    ROOT / ".venv" / "Scripts" / "python.exe",  # Windows
    ROOT / ".venv" / "bin" / "python",  # POSIX
]
PYTHON = next((path for path in _CANDIDATES if path and path.is_file()), Path(sys.executable))
CWD = Path(os.environ.get("UH_E2E_CWD") or ROOT)

pw_api = pytest.importorskip("playwright.sync_api", reason="e2e needs the test-only playwright")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


#: Le journal du serveur, ecrit DANS le depot : l artefact CI ne cherche que la.
LOG_DIR = Path(__file__).resolve().parents[2] / ".pytest-e2e"
LOG_NAME = "uh-web.log"

# --- pageerror, au niveau du CONTEXTE -------------------------------------- #
#: Le journal du test en cours. ``None`` hors test : une page qui survit à son
#: test ne doit pas écrire dans le suivant.
_GUARD_SINK: "list[str] | None" = None


class Server:
    """One ``uh web`` process, started and stopped by the test."""

    def __init__(
        self,
        home: Path,
        port: int,
        workspace: Path | None = None,
        extra_env: dict[str, str] | None = None,
        seed: "Callable[[Path], None] | None" = None,
    ) -> None:
        self.home = home
        self.port = port
        #: Appelé juste après la création du `UH_HOME`, AVANT `uh web` : c'est le
        #: seul moment où l'on peut y déclarer un fournisseur, puisque la sélection
        #: se fait au démarrage et que `uh web` n'a pas d'argument `--provider`.
        self.seed = seed
        #: Le workspace du serveur, quand le test en veut un jetable (panneau Git).
        self.workspace = workspace
        #: Variables d'environnement du serveur (un UHB sur port fermé, des runs jetables).
        self.extra_env = dict(extra_env or {})
        self.url = ""
        self.lines: list[str] = []
        self.proc: subprocess.Popen | None = None
        #: Le fil qui vide le tuyau du serveur jusqu'à sa mort (voir ``_pump``).
        self._reader: threading.Thread | None = None

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "Server":
        self.home.mkdir(parents=True, exist_ok=True)
        if self.seed is not None:
            self.seed(self.home)
        env = dict(os.environ, UH_HOME=str(self.home), PYTHONUNBUFFERED="1", **self.extra_env)
        command = [
            str(PYTHON),
            "-m",
            "uh",
            "web",
            "--no-open",
            "--no-uhb",
            "--port",
            str(self.port),
        ]
        if self.workspace is not None:
            command += ["--workspace", str(self.workspace)]
        self.proc = subprocess.Popen(
            command,
            cwd=str(CWD),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert self.proc.stdout is not None
        # Vider le tuyau dès maintenant, et jusqu'à la mort du serveur : c'est le
        # seul moyen de ne pas le bloquer (voir `_pump`).
        self._reader = threading.Thread(target=self._pump, name="uh-e2e-server-output", daemon=True)
        self._reader.start()
        deadline = time.time() + 45
        scanned = 0  # index de la prochaine ligne que la boucle doit relire
        while time.time() < deadline:
            while scanned < len(self.lines):
                match = re.search(
                    rf"(http://127\.0\.0\.1:{self.port}/\?token=\S+)", self.lines[scanned]
                )
                scanned += 1
                if match:
                    self.url = match.group(1)
                    self.wait_ready()
                    return self
            time.sleep(0.05)
            # Un serveur mort avant son URL ne mérite pas 45 s d'attente.
            if self.proc.poll() is not None and scanned >= len(self.lines):
                break
        raise AssertionError("server never printed its URL:\n" + "".join(self.lines[-12:]))

    def _pump(self) -> None:
        """Lire la sortie du serveur jusqu'à EOF, en gardant les dernières lignes.

        ``start()`` ne lisait ce tuyau que jusqu'à la ligne qui porte l'URL, puis
        plus personne. Or ``uh web`` écrit chaque requête (journal d'accès
        d'uvicorn) sur ce tuyau : quand il est plein, les threads se bloquent dans
        ``logging.emit`` et le serveur cesse de répondre à **tout**.

        Mesuré le 24/11 sur le test qui échouait : trois threads bloqués dans
        ``logging.emit``, 5,8 Ko en attente dans le tuyau, ``/healthz`` (sans
        authentification) en timeout à 3,5 s, puis **0,70 s** dès qu'on vide le
        tuyau. C'était le rouge e2e du 23/11 — ``test_p3_14_role``, second
        rechargement : le GET des messages n'arrivait jamais, et le test attendait
        30 s une réponse que le serveur ne pouvait plus produire.
        """
        stream = self.proc.stdout if self.proc else None
        if stream is None:
            return
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            # Un fichier par serveur : la suite en demarre un par test.
            log_path = LOG_DIR / f"{LOG_NAME}.{self.port}"
            log = log_path.open("a", encoding="utf-8", buffering=1)
            try:
                for line in stream:
                    self.lines.append(line)
                    log.write(re.sub(r"token=[^\s&\"']+", "token=***", line))
                    log.flush()
            finally:
                log.close()
                # Un serveur bavard ne doit pas faire grossir la mémoire du test.
                # Jamais avant l'URL : `start()` lit la liste par index, et couper
                # la tête décalerait cet index pendant la recherche.
                if self.url and len(self.lines) > 4000:
                    del self.lines[:2000]
        except (ValueError, OSError):  # tuyau fermé par `stop()`
            return

    def wait_ready(self, timeout: float = 30.0) -> "Server":
        """Block until uvicorn really answers, not until it prints its URL.

        The launcher prints ``UH web - http://…/?token=…`` *before* ``uvicorn.run``
        binds the port, so reading that line is not proof the server is up: a fast
        client (the e2e suite, a launcher timer) still gets ``connection refused``.
        ``/healthz`` is unauthenticated on purpose, so it is the right probe.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                httpx.get(self.base + "/healthz", timeout=2.0)
                return self
            except httpx.HTTPError:
                time.sleep(0.2)
        raise AssertionError("server never answered /healthz:\n" + "".join(self.lines[-12:]))

    def token(self) -> str:
        return self.url.split("token=", 1)[1]

    def stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - stubborn child
                self.proc.kill()
        # Le fil de lecture s'arrête de lui-même sur EOF ; on ferme et on l'attend
        # pour ne pas laisser un thread qui tient le tuyau d'un test à l'autre.
        try:
            if self.proc.stdout is not None:
                self.proc.stdout.close()
        except OSError:  # pragma: no cover - already closed
            pass
        if self._reader is not None:
            self._reader.join(timeout=2)
            self._reader = None
        self.proc = None


@pytest.fixture()
def make_server(tmp_path: Path):
    started: list[Server] = []

    def factory(
        name: str = "home",
        port: int | None = None,
        workspace: Path | None = None,
        extra_env: dict[str, str] | None = None,
        seed=None,
    ) -> Server:
        server = Server(
            tmp_path / name,
            port or free_port(),
            workspace=workspace,
            extra_env=extra_env,
            seed=seed,
        )
        started.append(server)
        started_server: Server = server.start()
        return started_server

    yield factory
    for server in started:
        server.stop()


@pytest.fixture()
def server(make_server: Callable[..., Server]) -> Server:
    return make_server()


@pytest.fixture()
def browser():
    with pw_api.sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        try:
            yield instance
        finally:
            instance.close()


def open_app(browser, server: Server, *, timezone_id: str | None = None):
    """A page on the app, with its own cookie jar, waiting for the composer.

    ``timezone_id`` place le NAVIGATEUR dans un autre fuseau que le serveur. C'est la seule
    façon de distinguer « aujourd'hui » calculé sur l'horloge du serveur de « aujourd'hui »
    calculé sur celle du poste : sans cela, les deux calendriers coïncident et le défaut
    reste invisible.
    """
    context = browser.new_context(timezone_id=timezone_id) if timezone_id else browser.new_context()
    page = context.new_page()
    page.goto(server.url, wait_until="domcontentloaded")
    page.wait_for_selector("#input", timeout=30000)
    # The shell wires itself after the first paint: give boot() a moment so the
    # composer is the wired one, not just the markup.
    page.wait_for_timeout(1500)
    return context, page


@pytest.fixture(autouse=True)
def page_error_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Une erreur JavaScript non attrapée fait échouer le test qui l'a produite.

    Branchée sur le CONTEXTE, pas dans ``open_app`` : neuf pages d'application
    sont ouvertes par un ``context.new_page()`` direct dans cinq fichiers, et une
    garde dans ``open_app`` n'en couvrait aucune. Les erreurs de transport
    (« Failed to fetch ») sont notées, jamais fatales : un 401 est le sujet de
    certains tests.
    """
    global _GUARD_SINK
    sink: list[str] = []
    _GUARD_SINK = sink

    from playwright.sync_api import Browser

    original_context = Browser.new_context
    original_page = Browser.new_page

    def guarded_context(self, *args, **kwargs):
        context = original_context(self, *args, **kwargs)
        guard_context(context, sink)
        return context

    def guarded_page(self, *args, **kwargs):
        page = original_page(self, *args, **kwargs)
        guard_context(page.context, sink)
        return page

    monkeypatch.setattr(Browser, "new_context", guarded_context)
    monkeypatch.setattr(Browser, "new_page", guarded_page)
    yield
    _GUARD_SINK = None


# --- sonde Entrée (branche jetable, jamais fusionnable) --------------------- #
#: Les événements du test en cours. Imprimés au fil de l'eau (visibles dans le
#: journal capturé par pytest) et re-joués à l'échec, pour ne pas avoir à lire
#: tout le test quand seul le dernier geste compte.
_PROBE_LOG: list[str] = []


def _capture_probe(text: str) -> None:
    if text.startswith("PROBE "):
        _PROBE_LOG.append(text)
        print(f"[enter-probe] {text}", flush=True)


@pytest.fixture(autouse=True)
def enter_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Instrumente chaque page ouverte : touche, submit, fetch, état des écouteurs."""
    global _PROBE_LOG
    _PROBE_LOG = []

    from playwright.sync_api import BrowserContext

    original = BrowserContext.new_page

    def patched(self, *args, **kwargs):
        page = original(self, *args, **kwargs)
        page.add_init_script(PROBE_INIT)
        page.on("console", lambda message: _capture_probe(message.text))
        return page

    monkeypatch.setattr(BrowserContext, "new_page", patched)
    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    """L'échec est un vrai ``FAILED``, pas une ``ERROR at teardown``.

    Mesuré sur #94 : la garde y remontait en erreur de démontage, ce qui se lit
    comme un problème d'infrastructure et se trie comme tel. Une erreur de la page
    est un échec du test qui l'a provoquée.

    La sonde, elle, ne décide de rien : elle joint ses derniers événements au
    rapport quand le test échoue, pour ne pas avoir à relire tout le run.
    """
    outcome = yield
    report = outcome.get_result()
    if report.when != "call":
        return
    if report.failed:
        if _PROBE_LOG:
            tail = _PROBE_LOG[-TAIL:]
            dump = "\n".join(f"  {line}" for line in tail)
            print(
                f"\n[enter-probe] 30 derniers evenements ({item.nodeid}) :\n{dump}",
                flush=True,
            )
            report.sections.append(("enter-probe", dump))
        return
    if report.skipped:
        return
    if not _GUARD_SINK or item.get_closest_marker("pageerror_ok") is not None:
        return
    errors = "\n  ".join(_GUARD_SINK[-5:])
    report.outcome = "failed"
    report.longrepr = f"erreur JavaScript non attrapée dans une page du test :\n  {errors}"


# --- fournisseur factice (G8, phase 5) -------------------------------------- #
# Déclaré ici plutôt que dans un module importé : une fixture appartient à
# `conftest.py`, et l'importer depuis un test le fait passer pour une redéfinition.
# `uh web` n'a pas d'argument `--provider` : le choix se fait dans la configuration
# lue au démarrage, donc dans le `UH_HOME` jetable, AVANT le lancement.

MODEL_ID = "fake-1b"


def seed_provider_into(home: Path, base_url: str) -> None:
    """Déclare le fournisseur factice dans un `UH_HOME`, avant tout démarrage."""
    from uh import config as uh_config
    from uh import keys as uh_keys

    previous = os.environ.get("UH_HOME")
    os.environ["UH_HOME"] = str(home)
    try:
        uh_keys.add_provider("fake", base_url, MODEL_ID, FAKE_KEY)
        uh_config.write_flat_key_preserving_tables("default_provider", "fake")
        uh_config.write_flat_key_preserving_tables("default_model", MODEL_ID)
    finally:
        if previous is None:
            os.environ.pop("UH_HOME", None)
        else:
            os.environ["UH_HOME"] = previous


@pytest.fixture()
def fake_provider(make_server):
    """Un `uh web` dont le fournisseur est le faux, et le faux lui-même."""
    from .fake_openai import FAKE_KEY, FakeOpenAI  # noqa: F401 - clé factice

    fake = FakeOpenAI().start()
    try:
        server = make_server(
            "home-fake",
            seed=lambda home: seed_provider_into(home, fake.base_url),
            extra_env={"OLLAMA_URL": "http://127.0.0.1:9"},
        )
        yield server, fake
    finally:
        fake.stop()


class FakeOllama:
    """Un Ollama factice qui répond vraiment, sur son propre port.

    Pourquoi un serveur et pas une route Playwright : le sélecteur de modèles est
    peuplé par `GET /api/tags` côté **serveur**, avant que la page n'existe. Une
    `page.route` posée après coup ne peut pas le rattraper, et fabriquer la réponse
    de `/api/models` figeait le panneau Machine (mesuré le 13/12). `UH_OLLAMA_URL`
    est le seul levier propre : UH croit parler à Ollama, et il parle à ceci.

    Les tags sont fixes : le harnais n'a pas à imiter un Ollama complet, seulement à
    exposer un modèle local pour que le parcours réel soit exerçable.
    """

    TAGS = ("lfm3",)

    def __init__(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.loads: list[dict] = []
        self.chats: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # noqa: A003 - silence
                return

            def _answer(self, payload: dict, status: int = 200) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802 - nom imposé par http.server
                if self.path.startswith("/api/tags"):
                    self._answer(
                        {
                            "models": [
                                {"name": tag, "size": 1_100_000_000, "digest": "x"}
                                for tag in outer.TAGS
                            ]
                        }
                    )
                elif self.path.startswith("/api/ps"):
                    self._answer({"models": []})
                else:
                    self._answer({"error": "not found"}, 404)

            def do_POST(self) -> None:  # noqa: N802 - nom imposé par http.server
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) or b"{}"
                try:
                    payload = json.loads(raw)
                except ValueError:
                    payload = {}
                if self.path.startswith("/api/show"):
                    self._answer({"capabilities": ["completion", "tools"]})
                elif self.path.startswith("/api/generate"):
                    outer.loads.append(payload)
                    self._answer({"done": True, "done_reason": "load", "load_duration": 1})
                elif self.path.startswith("/api/chat"):
                    outer.chats.append(payload)
                    self._answer({"message": {"content": "ok"}, "done": True})
                else:
                    self._answer({"error": "not found"}, 404)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture()
def fake_ollama():
    """Un Ollama local factice ; le serveur UH démarre avec `UH_OLLAMA_URL` dessus."""
    fake = FakeOllama()
    try:
        yield fake
    finally:
        fake.stop()
