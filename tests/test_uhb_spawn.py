"""`uh web` starting UHB: URL policy, one child, readiness, cleanup.

No real UHB, no real subprocess: the child is a fake process and readiness is a
stub, so the suite stays fast and offline. The one case that touches the system
is a missing binary, which is exactly how a broken spawn fails in practice.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from uh import cli, commands, uhb_spawn
from uh import config as uh_config
from uh import console as uh_console

URL = "http://127.0.0.1:8101"


@pytest.fixture(autouse=True)
def uhb_url(monkeypatch: pytest.MonkeyPatch) -> str:
    """conftest disables UHB globally; these tests name the loopback URL."""
    monkeypatch.setenv("UH_UHB_URL", URL)
    monkeypatch.setattr(uhb_spawn, "_RUNNING", None)
    return URL


class FakeProc:
    """The slice of ``Popen`` the module uses, with a settable exit code."""

    def __init__(self, returncode: int | None = None, pid: int = 4242) -> None:
        self._returncode = returncode
        self.pid = pid
        self.terminated = False
        self.killed = False
        self.waits = 0

    @property
    def returncode(self) -> int | None:
        return self._returncode

    def poll(self) -> int | None:
        return self._returncode

    def terminate(self) -> None:
        self.terminated = True
        self._returncode = 0

    def kill(self) -> None:
        self.killed = True
        self._returncode = -9

    def wait(self, timeout: float | None = None) -> int | None:
        self.waits += 1
        return self._returncode


def checkout(tmp_path: Path) -> Path:
    """A folder that looks like a UHB checkout (the marker file exists)."""
    root = tmp_path / "uhb-checkout"
    (root / "uhb" / "entrypoints").mkdir(parents=True)
    (root / "uhb" / "entrypoints" / "server.py").write_text("", encoding="utf-8")
    (root / "uhb" / "__init__.py").write_text('__version__ = "0.4.0"\n', encoding="utf-8")
    (root / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (root / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (root / "uhb" / "core" / "contract.py").write_text("APPROVAL_POLICY = 2\n", encoding="utf-8")
    return root


# --------------------------------------------------------------------------- #
# which URL, which checkout
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "value",
    ["http://127.0.0.1:8101", "http://localhost:8101", "http://[::1]:8101"],
)
def test_loopback_urls_are_accepted(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UH_UHB_URL", value)
    assert uhb_spawn.url() == value


@pytest.mark.parametrize(
    "value",
    ["", "http://192.168.1.10:8101", "http://uhb.example.com", "ftp://127.0.0.1:8101"],
)
def test_anything_but_loopback_disables_the_spawn(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UH_UHB_URL", value)
    assert uhb_spawn.url() is None
    assert uhb_spawn.ensure() is None, "no checkout, no child, and no exception"


def test_the_env_path_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    assert uhb_spawn.find_checkout() == root


def test_a_folder_without_the_server_module_is_not_a_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(tmp_path))
    monkeypatch.setattr(uhb_spawn.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert uhb_spawn.find_checkout() is None


# --------------------------------------------------------------------------- #
# ensure(): when not to start anything
# --------------------------------------------------------------------------- #
def test_disabled_means_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    monkeypatch.setattr(uhb_spawn, "find_checkout", lambda: calls.append("looked") or None)

    assert uhb_spawn.ensure(enabled=False) is None
    assert calls == [], "enabled=False must not even look for a checkout"


def test_a_listening_port_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    from uh import setup as setup_mod

    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: True)
    monkeypatch.setattr(setup_mod, "runtime_refusal", lambda *a, **k: "")
    calls: list = []
    monkeypatch.setattr(uhb_spawn, "find_checkout", lambda: calls.append("looked") or None)

    assert uhb_spawn.ensure() is None
    assert calls == [], "a UHB is already there: starting a second one is the bug"


# --------------------------------------------------------------------------- #
# ensure(): the real attempt
# --------------------------------------------------------------------------- #
def test_a_missing_checkout_is_one_readable_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    monkeypatch.setattr(uhb_spawn.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.delenv(uhb_spawn.ENV_PATH, raising=False)
    # Two ways to reach a backend must both be closed for this test to mean
    # "no backend at all":
    #   * a checkout — `Path.home` above already hides the real ones, but the
    #     discovery function is pinned too in case it learns a new root;
    #   * an installed `uhb` — `interpreter_candidates()` probes Python310 as
    #     well as the venv, so a package installed there was enough to make
    #     `ensure()` start a backend and the test fail with DID NOT RAISE.
    monkeypatch.setattr(uhb_spawn, "find_checkout", lambda: None)
    monkeypatch.setattr(uhb_spawn, "installed_interpreter", lambda: None)

    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn.ensure()

    assert uhb_spawn.ENV_PATH in str(caught.value)
    assert "Traceback" not in str(caught.value)


def test_the_child_is_started_with_the_right_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    seen: list = []
    proc = FakeProc()

    def runner(command, cwd, log):
        seen.append((command, cwd, log))
        return proc

    started = uhb_spawn.ensure(runner=runner, checker=lambda url, timeout: True)

    assert started is not None
    assert started.pid == 4242
    assert started.url == URL
    assert started.alive()
    command, cwd, log = seen[0]
    # The interpreter is the one that can import UHB, not necessarily the one
    # running UH: a 3.10 parent used to spawn a 3.10 UHB that died on
    # datetime.UTC before it could open the port.
    assert command[0] == uhb_spawn.interpreter(root)
    assert command[1:] == [
        "-m",
        "uhb.entrypoints.cli",
        "run",
        "--host",
        "127.0.0.1",
        "--port",
        "8101",
        "--mode",
        "chat",
    ], "the server module drops --port and --mode; the CLI honours them"
    # A cold start is read-only: nothing runs until the operator clicks Agent.
    assert uhb_spawn.MODE == "chat", "the default must not be able to write"
    assert uhb_spawn._supports_uhb(command[0], root), "the spawned interpreter must import UHB"
    assert cwd == root
    assert log.name == uhb_spawn.LOG_NAME
    assert uhb_spawn.running() is started


def test_one_child_per_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    launches: list = []

    def runner(command, cwd, log):
        launches.append(command)
        return FakeProc()

    first = uhb_spawn.ensure(runner=runner, checker=lambda url, timeout: True)
    again = uhb_spawn.ensure(runner=runner, checker=lambda url, timeout: True)

    assert first is again
    assert len(launches) == 1, "a second /web must not start a second UHB"


def test_a_child_that_never_answers_is_stopped_and_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    proc = FakeProc()

    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn.ensure(runner=lambda *a: proc, checker=lambda url, timeout: False, timeout=0.2)

    assert proc.terminated is True, "a UHB that never answers must not be left running"
    assert "did not answer" in str(caught.value)
    assert uhb_spawn.running() is None


def test_a_child_that_dies_during_startup_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)

    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn.ensure(
            runner=lambda *a: FakeProc(returncode=3),
            checker=lambda url, timeout: False,
            timeout=0.5,
        )

    assert "exited during startup" in str(caught.value)
    assert "uhb.log" in str(caught.value)


def _no_live_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep `stop_running` off the network.

    It asks a real UHB over HTTP before touching the process tree. With a UHB
    running on the machine (the normal state while `uh web` serves), the test
    stopped the operator's backend, and the "second call: nothing to stop"
    assertion saw a second 202 from that server instead of an empty tree.
    """
    monkeypatch.setattr(uhb_spawn, "request_shutdown", lambda *a, **k: False)


def test_stop_running_kills_the_child_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    _no_live_shutdown(monkeypatch)
    proc = FakeProc()
    uhb_spawn.ensure(runner=lambda *a: proc, checker=lambda url, timeout: True)

    assert uhb_spawn.stop_running() is True
    assert proc.terminated is True
    assert uhb_spawn.running() is None
    assert uhb_spawn.stop_running() is False, "second call: nothing to stop"


def test_a_stubborn_child_is_killed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = checkout(tmp_path)
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    _no_live_shutdown(monkeypatch)
    proc = FakeProc()
    uhb_spawn.ensure(runner=lambda *a: proc, checker=lambda url, timeout: True)

    def refuses(timeout=None):
        raise subprocess.TimeoutExpired(cmd="uhb", timeout=timeout or 0)

    monkeypatch.setattr(proc, "wait", refuses)
    uhb_spawn.stop_running(timeout=0.01)

    assert proc.killed is True


def test_a_real_spawn_of_a_missing_binary_is_a_spawn_error(tmp_path: Path) -> None:
    log = tmp_path / "uhb.log"
    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn._spawn(["definitely-not-a-binary-uh"], tmp_path, log)

    assert "cannot start UHB" in str(caught.value)
    assert log.exists(), "the log is opened before the spawn, so a failure leaves a trace"


# --------------------------------------------------------------------------- #
# the two callers
# --------------------------------------------------------------------------- #
def _web_args(**overrides) -> argparse.Namespace:
    base = dict(
        host=None,
        port=8765,
        no_open=True,
        allow_terminal=False,
        workspace=None,
        static_dir=None,
        no_uhb=False,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def test_uh_web_starts_uhb_by_default(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import uh.web.app as app_module

    monkeypatch.setattr(app_module, "run_server", lambda **kwargs: 0)
    started = uhb_spawn.Spawned(
        process=FakeProc(), url=URL, log=Path("C:/tmp/uhb.log"), checkout=Path("C:/tmp")
    )
    calls: list = []

    def fake_ensure():
        calls.append("ensure")
        return started

    monkeypatch.setattr(uhb_spawn, "ensure", fake_ensure)
    stopped: list = []
    monkeypatch.setattr(uhb_spawn, "stop_running", lambda: stopped.append(True) or True)

    assert cli.cmd_web(_web_args()) == 0

    assert calls == ["ensure"]
    assert stopped == [True], "the child stops with the server, whatever ended it"
    assert "UHB started" in capsys.readouterr().out


def test_no_uhb_flag_never_touches_uhb(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import uh.web.app as app_module

    monkeypatch.setattr(app_module, "run_server", lambda **kwargs: 0)
    calls: list = []
    monkeypatch.setattr(uhb_spawn, "ensure", lambda: calls.append("ensure") or None)
    # `cmd_web`'s finally still calls stop_running(), which asks a real UHB over
    # HTTP: without this, running the suite stops the operator's backend.
    _no_live_shutdown(monkeypatch)

    assert cli.cmd_web(_web_args(no_uhb=True)) == 0

    assert calls == []
    assert "UHB" not in capsys.readouterr().out


def test_a_failed_spawn_is_a_warning_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import uh.web.app as app_module

    monkeypatch.setattr(app_module, "run_server", lambda **kwargs: 0)

    def boom():
        raise uhb_spawn.SpawnError("no UHB checkout found")

    monkeypatch.setattr(uhb_spawn, "ensure", boom)
    _no_live_shutdown(monkeypatch)

    assert cli.cmd_web(_web_args()) == 0, "the UI still starts: UHB is optional"
    assert "UHB not started" in capsys.readouterr().err


def _session(tmp_path: Path) -> uh_console.ChatSession:
    class Stub:
        model = "stub:1b"

        def chat(self, messages, tools, **kwargs):
            return {"role": "assistant", "content": "ok", "tool_calls": []}

    return uh_console.ChatSession(
        provider_factory=lambda kind, model: Stub(),
        provider_kind="stub",
        chain=[("stub", Stub())],
        model="stub:1b",
        toolsets={},
        workspace=tmp_path,
        cfg=uh_config.load(),
        stream=True,
        store=None,
        max_iterations=2,
    )


def test_slash_web_reports_the_started_uhb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from uh.web import embedded

    class FakeServer:
        url = "http://127.0.0.1:8765/?token=t"
        alive = True

    monkeypatch.setattr(embedded, "start_in_background", lambda **kw: (FakeServer(), True))
    started = uhb_spawn.Spawned(
        process=FakeProc(), url=URL, log=Path("C:/tmp/uhb.log"), checkout=Path("C:/tmp")
    )
    calls: list = []

    def fake_ensure():
        calls.append("ensure")
        return started

    monkeypatch.setattr(uhb_spawn, "ensure", fake_ensure)

    result = commands.dispatch(_session(tmp_path), "/web")

    assert calls == ["ensure"]
    assert "UHB: started (pid 4242)" in result.out
    assert result.err == ""


def test_slash_web_says_why_uhb_is_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from uh.web import embedded

    class FakeServer:
        url = "http://127.0.0.1:8765/?token=t"
        alive = True

    monkeypatch.setattr(embedded, "start_in_background", lambda **kw: (FakeServer(), True))

    def boom():
        raise uhb_spawn.SpawnError("no UHB checkout found")

    monkeypatch.setattr(uhb_spawn, "ensure", boom)

    result = commands.dispatch(_session(tmp_path), "/web")

    assert "web UI: http://127.0.0.1:8765/?token=t" in result.out
    assert "UHB: not started (no UHB checkout found)" in result.out
    assert result.err == "", "the UI still runs: this is a note, not an error"


# --------------------------------------------------------------------------- #
# real subprocesses (Windows-only): the job object and a clean kill
# --------------------------------------------------------------------------- #
def test_job_for_never_raises_on_a_bogus_process() -> None:
    assert uhb_spawn._job_for(object()) is None  # type: ignore[arg-type]


@pytest.mark.skipif(__import__("os").name != "nt", reason="the job object is a Windows API")
def test_a_real_child_is_killed_and_leaves_no_orphan(tmp_path: Path) -> None:
    """A real process, a real job object, a real stop: no fake Popen in sight."""
    import time

    log = tmp_path / "child.log"
    process = uhb_spawn._spawn([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, log)
    try:
        assert process.poll() is None, "the child must be alive right after the spawn"
        assert process.pid in uhb_spawn._JOBS, "the child is in the kill-on-close job"
        child = uhb_spawn.Spawned(process=process, url=URL, log=log, checkout=tmp_path)
        child.stop(timeout=5.0)
        assert process.pid not in uhb_spawn._JOBS, "the job handle is closed with the child"
        deadline = time.monotonic() + 5.0
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert process.poll() is not None, "terminate() must really end the child"
    finally:
        if process.poll() is None:  # never leave a sleep behind
            process.kill()


def test_the_command_carries_the_mode_it_was_given() -> None:
    """`--mode` is the only lever on UHB's permissions: it must be explicit.

    The mode is a property of the process (there is no route to change it while it
    runs), so the interface can only switch it by restarting UHB with another
    `--mode`. Measured 2026-11-19: every request that needed `execute_code` was
    refused with "mode 'chat' has no tool 'execute_code'", and nothing in the page
    could change the profile.
    """
    command = uhb_spawn.build_command(8101, mode="chat")
    assert command[-2:] == ["--mode", "chat"]
    # The entry point that honours its flags: `uhb.entrypoints.server` ignores
    # --port and --mode (its __main__ calls serve() with no argv), which is how a
    # UH-spawned second brain stayed in read-only chat mode.
    assert uhb_spawn.MODULE == "uhb.entrypoints.cli", "server.py drops the flags"
    assert "run" in command and "--host" in command
    assert uhb_spawn.build_command(8101, mode="dev")[-2:] == ["--mode", "dev"]
    assert uhb_spawn.build_command(8101)[-2:] == ["--mode", uhb_spawn.MODE], "default unchanged"


# --------------------------------------------------------------------------- #
# E2 - the probe and the installed package
# --------------------------------------------------------------------------- #
def _hide_module(monkeypatch: pytest.MonkeyPatch, name: str, tmp_path: Path) -> None:
    """Make ``name`` unimportable in every child interpreter, without touching the venv.

    A directory in ``PYTHONPATH`` comes before ``site-packages``, so a module that
    raises ``ImportError`` at import time is what the child sees. This is how a Python
    that has ``httpx`` but not ``fastapi`` is reproduced for real, instead of being
    asserted on a string.
    """
    shim = tmp_path / f"shim-{name}"
    shim.mkdir()
    (shim / f"{name}.py").write_text("raise ImportError('absent on purpose')\n", encoding="utf-8")
    current = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", str(shim) + (os.pathsep + current if current else ""))


def test_the_probe_does_not_require_what_uhb_does_not_declare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """UHB declares ``httpx`` and nothing else; the probe must ask for nothing else.

    Measured 2026-11-29: ``uhb/pyproject.toml`` has ``dependencies = ["httpx>=0.25"]``
    while the probe imported ``fastapi``, a dependency of the optional RAG service and
    of UH's own ``dev`` extra. The UHB checkout's own virtualenv therefore failed the
    probe, and the spawn only worked because ``cwd=checkout`` let a 3.10 interpreter
    import the tree.
    """
    root = checkout(tmp_path)
    _hide_module(monkeypatch, "fastapi", tmp_path)
    uhb_spawn._INTERPRETERS.clear()

    assert uhb_spawn._supports_uhb(sys.executable, root) is True


def test_the_probe_accepts_the_python_floor_uhb_declares(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The floor is UHB's floor: 3.10, not 3.11.

    ``uhb/pyproject.toml`` says ``requires-python = ">=3.10"``, the UHB CI matrix runs
    3.10 to 3.13, and ``uhb/entrypoints/memory_routes.py`` deliberately uses
    ``timezone.utc`` because ``datetime.UTC`` only exists from 3.11. A guard stricter
    than the product refuses a backend that would have run.
    """
    root = checkout(tmp_path)
    assert uhb_spawn.MIN_UBH_PYTHON == (3, 10), "UHB declares >=3.10"
    assert uhb_spawn._supports_uhb(sys.executable, root) is True, "this venv is 3.10 and has httpx"


def test_without_a_checkout_the_installed_package_is_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pip-installed UHB has no checkout: `uh web` must still start it.

    ``pip install uh-harness[web] uhb-harness`` is the documented installation, and it
    produces no folder containing ``uhb/entrypoints/server.py``. Before this lot the
    spawn raised "no UHB checkout found" on such a machine, for ever.
    """
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    monkeypatch.setattr(uhb_spawn, "candidate_checkouts", lambda: [])
    monkeypatch.setattr(uhb_spawn, "installed_interpreter", lambda: sys.executable)
    from uh import setup as setup_mod

    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.4.0", source="interpreter"
        ),
    )
    seen: list = []

    def runner(command, cwd, log):
        seen.append((command, cwd))
        return FakeProc()

    started = uhb_spawn.ensure(runner=runner, checker=lambda url, timeout: True)

    assert started is not None, "an importable `uhb` is a backend, checkout or not"
    command, cwd = seen[0]
    assert command == [
        sys.executable,
        "-m",
        "uhb.entrypoints.cli",
        "run",
        "--host",
        "127.0.0.1",
        "--port",
        "8101",
        "--mode",
        "chat",
    ]
    assert started.checkout is None, "nothing to record as a checkout"
    assert cwd == uhb_spawn.spawn_cwd(), "an installed package runs from the dedicated empty folder"
    assert uhb_spawn.running() is started


def test_the_neutral_folder_holds_nothing_importable() -> None:
    """The child's cwd must not put anybody's modules ahead of the interpreter's.

    Two folders were wrong: the operator's current folder (a neighbouring ``uhb/``
    or ``tools.py`` wins) and UH's own package folder (on an installed copy that is
    ``site-packages/uh``, and ``import httpx`` could then load something else).
    """
    folder = uhb_spawn.spawn_cwd()
    package = Path(uhb_spawn.__file__).resolve().parent

    assert folder.is_dir()
    assert folder.resolve() != package, "never start from site-packages/uh"
    assert list(folder.rglob("*.py")) == [], "nothing importable is written here"
    assert list(folder.rglob("*.pth")) == [], "a .pth here would shadow the interpreter's paths"


def test_a_fake_uhb_in_the_current_folder_does_not_fool_the_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``find_spec('uhb')`` must answer about the interpreter, not about the cwd.

    A ``uhb/__init__.py`` next to the files the operator is working on made the
    probe accept an interpreter that has no package installed; the spawn then died
    further away, on a message that named neither the cause nor the folder.
    """
    fake = tmp_path / "projet"
    (fake / "uhb").mkdir(parents=True)
    (fake / "uhb" / "__init__.py").write_text("VERSION = 'faux'\n", encoding="utf-8")
    monkeypatch.chdir(fake)

    seen: dict[str, object] = {}
    real_run = uhb_spawn.subprocess.run

    def capture(cmd, **kwargs):
        seen["cwd"] = Path(str(kwargs.get("cwd") or ""))
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(uhb_spawn.subprocess, "run", capture)
    uhb_spawn._supports_uhb(sys.executable)

    # The property: the probe runs from `spawn_cwd`, never from the operator's
    # folder — otherwise a neighbouring `uhb/` would look like an installed
    # package. The result assertion below only holds on an interpreter that has
    # no `uhb` at all: this machine has one installed, so it is skipped there
    # instead of measuring the machine (it used to fail with Python 3.10).
    assert seen["cwd"] == uhb_spawn.spawn_cwd()
    if importlib.util.find_spec("uhb") is None:
        assert uhb_spawn._supports_uhb(sys.executable) is False, (
            "this interpreter has no installed uhb: a fake folder in the cwd must not count"
        )


def test_when_nothing_is_findable_the_error_names_the_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """« UHB unreachable » is not a cause. The error says what was looked for.

    Three distinct causes, three names: no checkout, no importable ``uhb``, and the
    interpreters that were tried. Without them the operator reads a symptom.
    """
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    monkeypatch.setattr(uhb_spawn, "candidate_checkouts", lambda: [])
    monkeypatch.setattr(uhb_spawn, "installed_interpreter", lambda: None)
    monkeypatch.setattr(
        uhb_spawn, "interpreter_candidates", lambda checkout=None: ["/opt/python3.10"]
    )
    monkeypatch.delenv(uhb_spawn.ENV_PATH, raising=False)

    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn.ensure()

    message = str(caught.value)
    assert "checkout" in message.lower()
    assert uhb_spawn.ENV_PATH in message, "the way out is named"
    assert "uhb-harness" in message, "what to install is named"
    assert "/opt/python3.10" in message, "what was tried is named"
    assert "Traceback" not in message


def test_every_child_capture_is_decoded_explicitly() -> None:
    """``text=True`` without ``encoding=`` decodes with the machine's codec.

    On a French Windows that is cp850/cp1252 and the PowerShell command line comes back
    mangled; the rule of this repository is a declared encoding on every child capture.
    """
    tree = ast.parse(Path(uhb_spawn.__file__).read_text(encoding="utf-8"))
    aliases = {"subprocess"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    aliases.add(alias.asname or "subprocess")
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "run" or not isinstance(node.func.value, ast.Name):
            continue
        if node.func.value.id not in aliases:
            continue
        keywords = {k.arg: k.value for k in node.keywords}
        text = keywords.get("text")
        if isinstance(text, ast.Constant) and text.value is True and "encoding" not in keywords:
            offenders.append(node.lineno)
    assert offenders == [], f"subprocess.run(text=True) sans encoding= aux lignes {offenders}"


# --------------------------------------------------------------------------- #
# GO112 : le second cerveau ne doit pas ouvrir de console Windows
# --------------------------------------------------------------------------- #
def test_windowless_interpreter_prefers_pythonw_beside_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uv livrait python.exe comme lanceur : pythonw.exe évite la console du petit-fils."""
    monkeypatch.setattr(uhb_spawn, "_IS_WINDOWS", True)
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    python = scripts / "python.exe"
    python.write_text("", encoding="utf-8")
    assert uhb_spawn.windowless_interpreter(str(python)) == str(python), "pas de pythonw : repli"

    windowless = scripts / "pythonw.exe"
    windowless.write_text("", encoding="utf-8")
    assert uhb_spawn.windowless_interpreter(str(python)) == str(windowless)
    assert uhb_spawn.windowless_interpreter(str(windowless)) == str(windowless)
    assert uhb_spawn.windowless_interpreter("C:/autre/python3.exe") == "C:/autre/python3.exe"


def test_windowless_interpreter_is_a_noop_off_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uhb_spawn, "_IS_WINDOWS", False)
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    python = scripts / "python.exe"
    python.write_text("", encoding="utf-8")
    (scripts / "pythonw.exe").write_text("", encoding="utf-8")

    assert uhb_spawn.windowless_interpreter(str(python)) == str(python)


def test_spawn_starts_uhb_with_pythonw_and_no_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le processus du second cerveau est lancé sans console, logs toujours redirigés."""
    monkeypatch.setattr(uhb_spawn, "_NO_WINDOW", 0x08000000)
    monkeypatch.setattr(
        uhb_spawn, "windowless_interpreter", lambda p: str(Path(p).with_name("pythonw.exe"))
    )
    seen: dict[str, object] = {}

    class FakeProcess:
        pid = 4242

    def fake_popen(argv: list[str], **kwargs: object) -> FakeProcess:
        seen["argv"] = argv
        seen["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(uhb_spawn.subprocess, "Popen", fake_popen)
    log = tmp_path / "uhb.log"

    process = uhb_spawn._spawn(
        ["C:/venv/Scripts/python.exe", "-m", "uhb.entrypoints.cli", "run"],
        tmp_path,
        log,
    )

    assert process.pid == 4242
    argv = seen["argv"]
    kwargs = seen["kwargs"]
    assert isinstance(argv, list) and isinstance(kwargs, dict)
    assert Path(argv[0]) == Path("C:/venv/Scripts/pythonw.exe")
    assert argv[1:] == ["-m", "uhb.entrypoints.cli", "run"]
    assert kwargs["creationflags"] == 0x08000000
    assert kwargs["stderr"] == subprocess.STDOUT, "les erreurs restent dans le journal"
    assert kwargs["stdout"] is not None, "la sortie reste redirigée vers uhb.log"
    assert kwargs["close_fds"] is True
