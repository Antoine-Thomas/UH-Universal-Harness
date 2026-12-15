"""Le moteur local: démarrer, arrêter, libérer la VRAM (U6/U3).

Aucun test ne lance un vrai ``llama-server`` : les sondes, la VRAM et le
processus sont injectés. Ce qui est prouvé ici, c'est la décision — refus sans
accord, refus d'un pid recyclé, ``keep_alive: 0`` et jamais ``taskkill`` sur le
service Ollama, et le cache WDDM nommé au lieu d'être déguisé en pénurie.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from uh import engine
from uh.web.app import create_app

TOKEN = "test-token-0123456789"
BASE = "http://127.0.0.1:8765"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class FakeChild:
    """Un enfant de laboratoire : il retient ce qu'on lui a demandé."""

    def __init__(self, pid: int = 4242, exit_after: int | None = None) -> None:
        self.pid = pid
        self.terminated = False
        self.killed = False
        self.waited: list[float] = []
        self._polls = 0
        self._exit_after = exit_after

    def poll(self) -> int | None:
        self._polls += 1
        if self._exit_after is not None and self._polls > self._exit_after:
            return 1
        return None

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float | None = None) -> int:
        self.waited.append(float(timeout or 0))
        return 0


def _configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path, Path]:
    binary = tmp_path / "llama-server.exe"
    binary.write_text("x", encoding="utf-8")
    model = tmp_path / "qwen4.gguf"
    model.write_text("x", encoding="utf-8")
    monkeypatch.setenv(engine.BINARY_ENV, str(binary))
    monkeypatch.setenv(engine.MODEL_ENV, str(model))
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("UH_HOME", str(home))
    monkeypatch.setattr(engine, "POLL_INTERVAL", 0.0)
    return binary, model, home


# --------------------------------------------------------------------------- #
# démarrer
# --------------------------------------------------------------------------- #
def test_start_refuses_without_an_explicit_click(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    spawned: list[Any] = []
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)

    with pytest.raises(engine.EngineError) as caught:
        engine.start(popen=lambda *a, **k: spawned.append(a) or FakeChild(), probe=lambda: True)

    assert caught.value.reason == "no_consent"
    assert caught.value.status == 403
    assert spawned == [], "aucun processus ne doit partir sans accord"


def test_start_says_which_variable_is_missing(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setenv(engine.MODEL_ENV, str(tmp_path / "absent.gguf"))
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)

    with pytest.raises(engine.EngineError) as caught:
        engine.start(True, popen=lambda *a, **k: FakeChild())

    assert caught.value.reason == "no_model"
    assert engine.MODEL_ENV in str(caught.value)


def test_start_spawns_hidden_and_records_the_pid(tmp_path, monkeypatch) -> None:
    binary, model, home = _configure(monkeypatch, tmp_path)
    child = FakeChild()
    calls: list[dict[str, Any]] = []
    seen = {"n": 0}

    def spawn(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return child

    def probe() -> bool:
        seen["n"] += 1
        return seen["n"] > 1  # la première sonde est négative : le serveur démarre

    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(engine, "status", lambda url=None: {"llama": {"running": True}})

    result = engine.start(True, popen=spawn, probe=probe)

    assert result["state"] == "started"
    assert calls, "le binaire doit être lancé"
    argv = calls[0]["argv"]
    assert argv[0].endswith("llama-server.exe")
    assert argv[1] == "-m" and argv[2] == str(model)
    assert "--port" in argv and "8000" in argv
    assert calls[0]["stdin"] == subprocess.DEVNULL
    assert calls[0]["cwd"] == str(model.parent)
    assert calls[0]["stdout"] is calls[0]["stderr"] or calls[0]["stderr"] == subprocess.STDOUT
    if engine._nt():
        assert calls[0]["creationflags"] == engine._no_window()
    record = json.loads((home / "engine.pid").read_text(encoding="utf-8"))
    assert record["pid"] == 4242


def test_a_server_that_never_answers_is_stopped_and_named(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    child = FakeChild()
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "status", lambda url=None: {"llama": {"running": False}})

    with pytest.raises(engine.EngineError) as caught:
        engine.start(True, popen=lambda *a, **k: child, probe=lambda: False, timeout=0.01)

    assert caught.value.reason == "start_timeout"
    assert child.terminated, "ce qu'on a lancé ne doit pas rester derrière"
    assert str(engine.log_path()) in str(caught.value)


def test_an_already_running_engine_is_not_spawned_twice(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "status", lambda url=None: {"llama": {"running": True}})
    spawned: list[Any] = []

    result = engine.start(True, popen=lambda *a, **k: spawned.append(a), probe=lambda: True)

    assert result["state"] == "already_running"
    assert spawned == []


# --------------------------------------------------------------------------- #
# arrêter
# --------------------------------------------------------------------------- #
def test_stop_refuses_a_recycled_pid(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    engine.pid_file().write_text(
        json.dumps({"pid": 999, "binary": "llama-server.exe"}), encoding="utf-8"
    )
    monkeypatch.setattr(engine, "_alive", lambda pid: True)
    monkeypatch.setattr(engine, "_command_line", lambda pid: r"C:\Windows\explorer.exe")
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "vram", lambda: {"measured": False})
    killed: list[int] = []
    monkeypatch.setattr(engine, "_kill", lambda pid, timeout=0: killed.append(pid) or True)

    with pytest.raises(engine.EngineError) as caught:
        engine.stop()

    assert caught.value.reason == "foreign_pid"
    assert killed == []
    assert not engine.pid_file().exists()


def test_stop_will_not_kill_an_unidentified_server_on_the_port(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: True)
    monkeypatch.setattr(engine, "_pid_on_port", lambda port: 777)
    monkeypatch.setattr(engine, "_command_line", lambda pid: r"C:\Other\tool.exe")
    monkeypatch.setattr(engine, "vram", lambda: {"measured": False})
    monkeypatch.setattr(
        engine, "_kill", lambda pid, timeout=0: pytest.fail("rien ne doit être tué")
    )

    with pytest.raises(engine.EngineError) as caught:
        engine.stop()

    assert caught.value.reason == "foreign_server"


def test_stop_kills_a_hand_started_llama_server(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    answers = {"up": True}
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: answers["up"])
    monkeypatch.setattr(engine, "_pid_on_port", lambda port: 777)
    monkeypatch.setattr(engine, "_command_line", lambda pid: r"C:\llama\llama-server.exe -m x.gguf")
    monkeypatch.setattr(
        engine, "_kill", lambda pid, timeout=0: answers.__setitem__("up", False) or True
    )
    monkeypatch.setattr(engine, "vram", lambda: {"measured": False})
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)

    result = engine.stop()

    assert result["stopped"] is True
    assert result["port_open"] is False


# --------------------------------------------------------------------------- #
# VRAM
# --------------------------------------------------------------------------- #
def test_free_vram_asks_ollama_to_unload_and_never_kills_the_service(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: True)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 1353,
            "free_mb": 6669,
            "total_gb": 8.0,
            "used_gb": 1.3,
            "free_gb": 6.5,
        },
    )
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content or b"{}")
        calls.append((request.method, request.url.path, payload))
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "qwen4:latest"}]})
        return httpx.Response(200, json={"done": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = engine.free_vram(True, client=client)

    assert result["unloaded"] == ["qwen4:latest"]
    keep_alive = [c for c in calls if c[1] == "/api/generate"]
    assert keep_alive == [("POST", "/api/generate", {"model": "qwen4:latest", "keep_alive": 0})]


def test_freeing_vram_with_nothing_to_unload_does_not_blame_the_desktop(
    tmp_path, monkeypatch
) -> None:
    """Mesuré le 12/12 : la phrase disait « dont le bureau Windows » alors que la
    carte était tenue par un jeu. Nommer les causes possibles, pas un coupable."""
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: True)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 7512,
            "free_mb": 506,
            "total_gb": 8.0,
            "used_gb": 7.3,
            "free_gb": 0.5,
        },
    )
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    monkeypatch.setattr(engine, "gpu_processes", lambda: [])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(200, json={"done": True})

    result = engine.free_vram(True, client=httpx.Client(transport=httpx.MockTransport(handler)))

    assert result["unloaded"] == []
    assert "bureau Windows" not in result["sentence"]
    assert "jeu" in result["sentence"] and "cache WDDM" in result["sentence"]


def test_naming_processes_only_when_the_card_is_really_loaded() -> None:
    """À 2,2 Go sur 8, nommer `explorer.exe` serait du bruit (mesuré le 12/12)."""
    assert engine._worth_naming({"measured": True, "total_mb": 8192, "free_mb": 5809}) is False
    assert engine._worth_naming({"measured": True, "total_mb": 8192, "free_mb": 506}) is True
    assert engine._worth_naming({"measured": False}) is False


def test_a_lightly_used_card_says_nothing_about_its_processes(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: True)
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 2209,
            "free_mb": 5809,
            "total_gb": 8.0,
            "used_gb": 2.2,
            "free_gb": 5.7,
        },
    )

    state = engine.status()

    assert "La carte est utilisée par" not in state["sentence"]
    assert state["gpu_processes"] == []


def test_gpu_processes_parses_the_driver_and_never_invents_memory(monkeypatch) -> None:
    monkeypatch.setattr(
        engine,
        "_run",
        lambda *a, **k: (
            "26084, TextInputHost.exe, [N/A]\n"
            "6940, F:\\SteamLibrary\\steamapps\\common\\Cyberpunk 2077\\bin\\x64\\Cyberpunk2077.exe, [N/A]"
        ),
    )

    found = engine.gpu_processes()

    assert [item["name"] for item in found] == ["TextInputHost.exe", "Cyberpunk2077.exe"]
    assert found[1]["pid"] == 6940
    assert found[1]["used_mb"] is None, "WDDM ne donne pas la mémoire par processus"


def test_gpu_processes_keeps_the_number_when_the_driver_gives_one(monkeypatch) -> None:
    monkeypatch.setattr(engine, "_run", lambda *a, **k: "6940, Cyberpunk2077.exe, 5120")

    assert engine.gpu_processes() == [{"pid": 6940, "name": "Cyberpunk2077.exe", "used_mb": 5120}]


def test_the_sentence_names_the_program_that_holds_the_card(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: False)
    monkeypatch.setattr(
        engine,
        "gpu_processes",
        lambda: [{"pid": 6940, "name": "Cyberpunk2077.exe", "used_mb": None}],
    )
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 7642,
            "free_mb": 550,
            "total_gb": 8.0,
            "used_gb": 7.5,
            "free_gb": 0.5,
        },
    )

    state = engine.status()

    assert "Cyberpunk2077.exe (pid 6940)" in state["sentence"]
    assert "le pilote ne donne pas la VRAM par processus" in state["sentence"]
    assert "7.5 Go utilisés au total" in state["sentence"]
    assert state["gpu_processes"] == [{"pid": 6940, "name": "Cyberpunk2077.exe", "used_mb": None}]


def test_free_vram_refuses_without_a_click(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)

    with pytest.raises(engine.EngineError) as caught:
        engine.free_vram(False)

    assert caught.value.reason == "no_consent"


def test_ghost_vram_is_named_instead_of_read_as_a_shortage(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: False)
    # Le pilote ne nomme personne : c'est le cas où la phrase à deux causes parle.
    monkeypatch.setattr(engine, "gpu_processes", lambda: [])
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 7884,
            "free_mb": 308,
            "total_gb": 8.0,
            "used_gb": 7.7,
            "free_gb": 0.3,
        },
    )

    state = engine.status()

    assert state["ghost"] is True
    assert state["sentence"] == engine.GHOST_SENTENCE
    assert "0.3 Go" not in state["sentence"]
    # Une carte pleine n'est pas forcément un cache WDDM : une fenêtre de jeu ou un
    # navigateur tient la même mémoire. La phrase doit laisser les deux portes
    # ouvertes, sinon elle envoie l'utilisateur redémarrer pour rien.
    assert "cache WDDM" in state["sentence"]
    assert "jeu" in state["sentence"]


def test_a_running_engine_is_named_with_its_memory(tmp_path, monkeypatch) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: True)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "_pid_on_port", lambda port: 777)
    monkeypatch.setattr(engine, "_alive", lambda pid: True)
    monkeypatch.setattr(engine, "_command_line", lambda pid: r"C:\llama\llama-server.exe")
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 7884,
            "free_mb": 308,
            "total_gb": 8.0,
            "used_gb": 7.7,
            "free_gb": 0.3,
        },
    )

    state = engine.status()

    assert state["llama"]["running"] is True
    assert state["llama"]["managed"] is True
    assert "port 8000" in state["sentence"] and "7.7 Go" in state["sentence"]
    assert state["ghost"] is False


# --------------------------------------------------------------------------- #
# routes
# --------------------------------------------------------------------------- #
def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(parents=True, exist_ok=True)
    return create_app(
        token=TOKEN,
        port=8765,
        workspace=tmp_path,
        provider_factory=lambda kind, model: object(),
        kind="stub",
        model="stub:1b",
    )


def call(app: Any, method: str, path: str, payload: dict[str, Any] | None = None) -> httpx.Response:
    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
            return await client.request(method, path, json=payload, headers=AUTH)

    return asyncio.run(go())


def test_the_status_route_answers_without_a_running_engine(tmp_path, monkeypatch) -> None:
    app = make_app(tmp_path, monkeypatch)
    monkeypatch.setattr(
        engine,
        "status",
        lambda url=None: {
            "llama": {"running": False},
            "vram": {"measured": False},
            "sentence": "aucun",
        },
    )

    response = call(app, "GET", "/api/engine/status")

    assert response.status_code == 200
    assert response.json()["llama"]["running"] is False


def test_the_start_route_refuses_without_confirm_and_says_why(tmp_path, monkeypatch) -> None:
    app = make_app(tmp_path, monkeypatch)

    response = call(app, "POST", "/api/engine/start", {})

    assert response.status_code == 403
    assert "clic explicite" in response.json()["detail"]


def test_the_stop_route_needs_a_confirmation(tmp_path, monkeypatch) -> None:
    app = make_app(tmp_path, monkeypatch)

    response = call(app, "POST", "/api/engine/stop", {})

    assert response.status_code == 400


# --------------------------------------------------------------------------- #
# budget de démarrage (proportionnel au poids du .gguf)
# --------------------------------------------------------------------------- #
def test_the_start_budget_follows_the_model_size(monkeypatch) -> None:
    """Mesuré le 12/12 : 35 Go ne chargent pas en 120 s."""
    monkeypatch.delenv(engine.START_TIMEOUT_ENV, raising=False)

    assert engine.start_budget(size_gb=1.0) == engine.START_TIMEOUT, "plancher"
    assert engine.start_budget(size_gb=35.2) == pytest.approx(352.0)
    assert engine.start_budget(size_gb=500.0) == engine.START_TIMEOUT_MAX, "plafond"
    assert engine.start_budget() == engine.START_TIMEOUT, "taille inconnue : plancher"


def test_the_operator_can_force_the_budget(monkeypatch) -> None:
    monkeypatch.setenv(engine.START_TIMEOUT_ENV, "45")
    assert engine.start_budget(size_gb=35.0) == 45.0

    monkeypatch.setenv(engine.START_TIMEOUT_ENV, "trois")
    with pytest.raises(engine.EngineError) as caught:
        engine.start_budget(size_gb=35.0)

    assert caught.value.status == 400
    assert "pas un nombre de secondes" in str(caught.value)


def test_a_server_that_never_answers_names_the_budget_and_the_way_out(
    tmp_path, monkeypatch
) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)

    with pytest.raises(engine.EngineError) as caught:
        engine.start(confirm=True, popen=lambda *a, **k: FakeChild(), timeout=1)

    assert caught.value.status == 504
    assert engine.START_TIMEOUT_ENV in str(caught.value)
    assert "budget calculé sur" in str(caught.value)


def test_the_budget_counts_every_shard_of_a_split_model(tmp_path, monkeypatch) -> None:
    """Mesuré le 12/12 : 12,5 Go comptés pour un modèle de 32,8 Go en deux fragments."""
    monkeypatch.delenv(engine.START_TIMEOUT_ENV, raising=False)
    for index in (1, 2):
        shard = tmp_path / f"qwen4-0000{index}-of-00002.gguf"
        shard.write_bytes(b"x" * (1024 * 1024))  # 1 Mio par fragment

    first = tmp_path / "qwen4-00001-of-00002.gguf"
    assert engine._model_size_gb(first) == pytest.approx(2 / 1024, rel=0.01)

    # Le budget reste au plancher pour 2 Mio, mais il lit bien les DEUX fichiers :
    # le doublement se voit sur la taille, pas sur un budget déjà plafonné.
    assert engine.start_budget(first) == engine.START_TIMEOUT


def test_the_process_name_is_split_on_the_driver_separator_whatever_the_host() -> None:
    """Le pilote rend un chemin Windows **ou** POSIX selon la machine.

    `os.path.basename` ne coupe que le séparateur de l'hôte : sur Linux, un
    chemin Windows revenait entier (CI Ubuntu de la PR #149, mesuré le 12/12).
    """
    assert engine._process_name(r"F:\SteamLibrary\bin\x64\Cyberpunk2077.exe") == (
        "Cyberpunk2077.exe"
    )
    assert engine._process_name("/usr/lib/llama-server") == "llama-server"
    assert engine._process_name("  llama-server.exe  ") == "llama-server.exe"
    assert engine._process_name("") == ""


def test_gpu_processes_never_calls_the_host_basename(monkeypatch) -> None:
    """Contre-épreuve portable : le code ne dépend plus de `os.path.basename`."""

    def boom(_path):
        raise AssertionError("basename de l'hôte appelé : le nom dépendrait de la plateforme")

    monkeypatch.setattr(engine.os.path, "basename", boom)
    monkeypatch.setattr(engine, "_run", lambda *a, **k: r"42, F:\bin\llama-server.exe, [N/A]")

    assert engine.gpu_processes() == [{"pid": 42, "name": "llama-server.exe", "used_mb": None}]


# --------------------------------------------------------------------------- #
# T12 / T3 — budget de démarrage exposé avant le clic, et mort précoce nommée
# --------------------------------------------------------------------------- #
def test_the_start_budget_covers_the_edge_sizes(monkeypatch) -> None:
    monkeypatch.delenv(engine.START_TIMEOUT_ENV, raising=False)

    assert engine.start_budget(None) == engine.START_TIMEOUT
    assert engine.start_budget(None, size_gb=0) == engine.START_TIMEOUT
    assert engine.start_budget(None, size_gb=8.0) == engine.START_TIMEOUT, "plancher 120 s"
    assert engine.start_budget(None, size_gb=20.3) == pytest.approx(203.0)
    assert engine.start_budget(None, size_gb=32.7) == pytest.approx(327.0)
    assert engine.start_budget(None, size_gb=100.0) == engine.START_TIMEOUT_MAX, "plafond 900 s"


def test_the_status_announces_the_budget_before_the_click(tmp_path, monkeypatch) -> None:
    """20,3 Go de modèle ⇒ budget calculé 203 s, exposé par `/api/engine/status`."""
    _configure(monkeypatch, tmp_path)
    monkeypatch.delenv(engine.START_TIMEOUT_ENV, raising=False)
    monkeypatch.setattr(engine, "llama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "ollama_answers", lambda url=None: False)
    monkeypatch.setattr(engine, "record", lambda: None)
    monkeypatch.setattr(engine, "gpu_processes", lambda: [])
    monkeypatch.setattr(engine, "_model_size_gb", lambda model: 20.3)
    monkeypatch.setattr(
        engine,
        "vram",
        lambda: {
            "measured": True,
            "total_mb": 8192,
            "used_mb": 2048,
            "free_mb": 6144,
            "total_gb": 8.0,
            "used_gb": 2.0,
            "free_gb": 6.0,
        },
    )

    state = engine.status()

    assert state["llama"]["size_gb"] == 20.3
    assert state["llama"]["budget_s"] == 203
    assert state["llama"]["oversized"] is True


def test_an_engine_that_dies_before_being_ready_is_not_a_timeout(tmp_path, monkeypatch) -> None:
    """Mesuré le 15/12 : GGUF fragmenté sans son premier fragment ⇒ mort en 0,24 s.

    Le message doit dire le code, la durée réelle et la dernière ligne du journal,
    pas accuser le budget (« n'a pas répondu en 203 s »).
    """
    _configure(monkeypatch, tmp_path)
    log = engine.log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(
        "0.00.232 E llama_model_load: error loading model: illegal split file idx: 1 (file: x.gguf)\n",
        encoding="utf-8",
    )
    child = FakeChild(exit_after=0)

    with pytest.raises(engine.EngineError) as caught:
        engine.start(True, popen=lambda *a, **k: child, probe=lambda: False, timeout=5)

    assert caught.value.reason == "start_exited"
    assert caught.value.status == 503
    assert "s'est arrêté en" in str(caught.value)
    assert "code 1" in str(caught.value)
    assert "illegal split file idx: 1" in str(caught.value)
    assert str(log) in str(caught.value)
    assert "n'a pas répondu" not in str(caught.value)
