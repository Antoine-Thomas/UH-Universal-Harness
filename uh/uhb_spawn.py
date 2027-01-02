"""Starting UHB from ``uh web``: one entry point, two processes, one window.

The cockpit is not useful without the second brain, and asking a user to open a
terminal and type ``python -m uhb.entrypoints.server`` defeats the desktop
shortcut. So ``uh web`` starts UHB itself when it can find a backend: a source
checkout (``uhb/entrypoints/server.py``), or, on an installed pair
(``pip install uh-*``), an interpreter that can import the ``uhb`` package.

Guard rails, because this spawns a process the user did not name:

* **loopback only** - the URL comes from ``UH_UHB_URL`` (default
  ``http://127.0.0.1:8101``) and is refused when it is not loopback, exactly as
  the ``uhb`` toolset does. No spawn for a remote control plane;
* **never twice** - if something already answers on the port (the user's own
  UHB, a leftover), nothing is started. A second server on one port is an error;
* **invisible** - ``CREATE_NO_WINDOW`` on Windows: the shortcut already hides its
  console, a child window would undo that;
* **not fatal** - a missing checkout, a UHB too old to boot, a port taken: one
  warning line, and the UI runs without it. The tools are simply absent, which
  the console already reports as ``UHB: …`` or nothing;
* **no orphan** - :func:`stop_running` is called from the same ``finally`` that
  stops the web server, including on Ctrl+C.

The child writes to ``$UH_HOME/uhb.log``: a hidden window cannot show a
traceback, and an empty log would make a failed spawn impossible to diagnose.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, List, Optional

if TYPE_CHECKING:  # pragma: no cover - annotations only
    import httpx
from urllib.parse import urlsplit

from .config import uh_home

ENV_PATH = "UH_UHB_PATH"
DEFAULT_URL = "http://127.0.0.1:8101"
#: The entry point that HONOURS the flags. `python -m uhb.entrypoints.server`
#: accepts `--port`/`--mode` on the command line and ignores both: its `__main__`
#: calls `serve()` with no argument parsing, so the port fell back to the default
#: (which happens to be the one we wanted) and the mode stayed `chat` forever.
#: Measured 2026-11-19: a UH-spawned UHB answered `mode: "chat"` while its command
#: line said `--mode dev`, and every `execute_code` was refused 403.
MODULE = "uhb.entrypoints.cli"
#: Read-only by default: a cold start can look at the conversation, but nothing
#: runs until the operator clicks "Agent" (header badge or the Décision card). A
#: default that can write means every error - a model inventing a tool, a replayed
#: call - happens with write access the user never granted.
MODE = "chat"
LOG_NAME = "uhb.log"
START_TIMEOUT = 5.0
STOP_TIMEOUT = 5.0
#: How long the graceful route gets to accept, and how long the port gets to close.
SHUTDOWN_ASK_TIMEOUT = 3.0
SHUTDOWN_CLOSE_TIMEOUT = 5.0
#: UHB's own token, same three names it resolves in `uhb/entrypoints/shutdown.py`:
#: the environment wins, then an explicit path, then the file it writes on first
#: use. UH reads it; it never prints it, never logs it, never puts it in argv.
SHUTDOWN_TOKEN_ENV = "UHB_SHUTDOWN_TOKEN"
SHUTDOWN_TOKEN_FILE_ENV = "UHB_SHUTDOWN_TOKEN_FILE"
#: The operator's secret for the two routes that *run code* (P0-3A). Same resolution
#: as the shutdown token, a different secret on purpose: one leaked token should cost
#: one capability, not all of them. UH never creates it.
OPERATOR_TOKEN_ENV = "UHB_OPERATOR_TOKEN"
OPERATOR_TOKEN_FILE_ENV = "UHB_OPERATOR_TOKEN_FILE"
_MARKER = Path("uhb") / "entrypoints" / "server.py"

#: ``CREATE_NO_WINDOW``: no console for the child (Windows only, 0 elsewhere).
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_IS_WINDOWS = os.name == "nt"


def windowless_interpreter(python: str) -> str:
    """Prefer ``pythonw.exe`` beside ``python.exe`` on Windows (GO112).

    A virtualenv built by ``uv`` ships ``python.exe`` as a launcher trampoline
    that re-spawns the base interpreter as a child process. ``CREATE_NO_WINDOW``
    applies to the trampoline, not to the grandchild it creates, so the second
    brain UHB opened a visible console window at startup. ``pythonw.exe`` exists
    beside it and is GUI-subsystem on both hops: Windows never allocates a
    console for it. Logs are unaffected - the spawn redirects stdout/stderr to
    ``$UH_HOME/uhb.log`` through explicit handles, which pythonw honours.
    """
    if not _IS_WINDOWS:
        return python
    path = Path(python)
    if path.name.lower() != "python.exe":
        return python
    windowless = path.with_name("pythonw.exe")
    return str(windowless) if windowless.is_file() else python


StatusCheck = Callable[[str, float], bool]


class SpawnError(RuntimeError):
    """UHB could not be started. The message is user-facing, never a traceback."""


def _loopback(url: str) -> bool:
    host = (urlsplit(url).hostname or "").strip("[]").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    try:
        import ipaddress

        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def url() -> Optional[str]:
    """The UHB URL to serve next to the UI, or ``None`` when it must not be served.

    ``None`` for three different reasons, all normal: the variable is unset (the
    default applies), the variable is empty (the user disabled UHB), or the value
    is not an http(s) loopback URL - refusing costs one line, contacting a remote
    "UHB" costs the local-first promise.
    """
    raw = os.environ.get("UH_UHB_URL")
    value = (DEFAULT_URL if raw is None else raw).strip()
    if not value:
        return None
    if urlsplit(value).scheme not in {"http", "https"}:
        return None
    return value.rstrip("/") if _loopback(value) else None


def _port(url_value: str) -> int:
    parts = urlsplit(url_value)
    return parts.port or (443 if parts.scheme == "https" else 80)


def port_open(url_value: str, timeout: float = 0.3) -> bool:
    """True when something listens on the host:port — no HTTP, just a connect."""
    parts = urlsplit(url_value)
    host = (parts.hostname or "127.0.0.1").strip("[]")
    try:
        with socket.create_connection((host, _port(url_value)), timeout=timeout):
            return True
    except OSError:
        return False


def status_ok(url_value: str, timeout: float = 1.0) -> bool:
    """True when UHB answers ``GET /status`` with 200."""
    import httpx

    try:
        response = httpx.get(f"{url_value}/status", timeout=timeout)
    except Exception:  # noqa: BLE001 - readiness is a state, not an exception
        return False
    return response.status_code == 200


def candidate_checkouts() -> List[Path]:
    """Where a UHB checkout may be, most explicit first.

    ``UH_UHB_PATH`` wins and is the only way to name an unusual location. The
    rest are the layouts this machine actually uses: the public repository next
    to the home directory, and the private one inside ``hermes-home-vision``.
    """
    found: List[Path] = []
    configured = (os.environ.get(ENV_PATH) or "").strip()
    if configured:
        found.append(Path(configured).expanduser())
    home = Path.home()
    found.extend(
        [
            home / "UHB-Universal-Harness-Backend",
            home / "hermes-home-vision" / "uhb",
            home / "uhb",
        ]
    )
    return found


def find_checkout() -> Optional[Path]:
    """The first candidate that actually contains the server module."""
    for candidate in candidate_checkouts():
        if (candidate / _MARKER).is_file():
            return candidate
    return None


def spawn_cwd() -> Path:
    """The folder the installed package (and the probe that accepts it) runs from.

    A child started from the operator's current folder puts their files at the
    head of ``sys.path``: a neighbouring ``uhb/`` or ``tools.py`` wins over the
    standard library and over the installed package. UH's own package folder is
    worse - it would put ``uh``'s modules first, and on an installed copy that
    folder lives in site-packages. This dedicated folder is created empty and
    nothing importable is ever written into it.
    """
    from .toolsets.memory import uh_home

    path = uh_home() / "spawn"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _log_path() -> Path:
    from .toolsets.memory import uh_home

    home = uh_home()
    home.mkdir(parents=True, exist_ok=True)
    return home / LOG_NAME


def _command(python: str, port: int, mode: Optional[str] = None) -> List[str]:
    """The child command line, with the execution mode made explicit."""
    return [
        python,
        "-m",
        MODULE,
        "run",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--mode",
        str(mode or MODE),
    ]


def build_command(
    port: int,
    checkout: Optional[Path] = None,
    mode: Optional[str] = None,
    python: Optional[str] = None,
) -> List[str]:
    """The child command: a UHB-capable interpreter, the same checkout, the port.

    ``python`` is named by the caller when it already knows which interpreter can
    run UHB (the installed-package case has no checkout to derive it from).
    ``mode`` is the execution profile UHB starts with - it is a property of the
    PROCESS, not a per-request setting, which is why the interface has to restart
    it to change it (and why "just switch to dev" used to lead nowhere). Defaults
    to the module constant ``MODE``.
    """
    return _command(python or interpreter(checkout), port, mode)


#: UHB's own floor, not a stricter one of ours: ``uhb/pyproject.toml`` declares
#: ``requires-python = ">=3.10"``, its CI runs 3.10 to 3.13 on three systems, and
#: ``uhb/entrypoints/memory_routes.py`` deliberately uses ``timezone.utc`` because
#: ``datetime.UTC`` only exists from 3.11 - the alias UHB used to need is gone.
#: The interpreter running UH is not always one that can run UHB: a bare 3.12
#: without ``httpx`` dies at import, and the cockpit then says "uhb unreachable"
#: with no reason. So the probe asks for what UHB actually depends on - ``httpx``
#: and nothing else - and never for a development extra.
MIN_UBH_PYTHON = (3, 10)
_ENV_PYTHON = "UH_UHB_PYTHON"
#: With a checkout, the marker file is the proof of provenance and ``cwd`` makes
#: the package importable: only the version and ``httpx`` have to be checked.
_PROBE = "import sys\nif sys.version_info < (3, 10): raise SystemExit(1)\nimport httpx\n"
#: Without one, the installed package is the only provenance, so it is required
#: to be importable from that interpreter - this is the pip-installed case.
_PROBE_INSTALLED = _PROBE + (
    "import importlib.util\nraise SystemExit(0 if importlib.util.find_spec('uhb') else 1)\n"
)
_INTERPRETERS: dict = {}


def _supports_uhb(executable: str, checkout: Optional[Path] = None) -> bool:
    """Ask the interpreter instead of guessing from its name.

    ``checkout`` decides what counts as proof: a checkout is a folder UHB runs
    from (``cwd`` puts it on ``sys.path``), an installed package has to be
    importable by that interpreter. Both need UHB's floor and ``httpx``.

    Without a checkout the probe runs from :func:`spawn_cwd`, never from the
    caller's folder: a ``uhb/`` sitting next to the operator's files would make
    ``find_spec`` succeed for an interpreter that has no package installed, and
    the spawn would then fail somewhere else with a worse message.
    """
    code = _PROBE if checkout is not None else _PROBE_INSTALLED
    try:
        result = subprocess.run(
            [executable, "-c", code],
            capture_output=True,
            cwd=str(checkout) if checkout is not None else str(spawn_cwd()),
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _checkout_python(checkout: Optional[Path]) -> Optional[str]:
    """The UHB checkout's own virtualenv, when it has one: it is the right answer."""
    if checkout is None:
        return None
    for candidate in (
        checkout / ".venv" / "Scripts" / "python.exe",
        checkout / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def interpreter_candidates(checkout: Optional[Path] = None) -> List[str]:
    """Interpreters worth probing, the most specific first."""
    import shutil

    found: List[str] = []
    override = (os.environ.get(_ENV_PYTHON) or "").strip()
    if override:
        found.append(override)
    own = _checkout_python(checkout)
    if own:
        found.append(own)
    found.append(sys.executable)
    for name in ("python3.13", "python3.12", "python3.11", "python3"):
        path = shutil.which(name)
        if path:
            found.append(path)
    if os.name == "nt":
        roots = [
            Path(os.environ.get("LOCALAPPDATA") or "") / "Programs" / "Python",
            Path(os.environ.get("ProgramFiles") or r"C:\Program Files"),
        ]
        for root in roots:
            if not root.is_dir():
                continue
            for folder in sorted(root.glob("Python3*"), reverse=True):
                executable = folder / "python.exe"
                if executable.is_file():
                    found.append(str(executable))
    unique: List[str] = []
    seen = set()
    for item in found:
        key = os.path.normcase(os.path.abspath(item))
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def interpreter(checkout: Optional[Path] = None) -> str:
    """The interpreter UHB will run under: UHB's floor, with ``httpx``, if one exists.

    Falls back to the running interpreter on purpose: the caller that must decide
    "is there a backend at all" asks :func:`installed_interpreter`, which returns
    the absence instead of a stand-in.
    """
    key = str(checkout) if checkout is not None else ""
    cached = _INTERPRETERS.get(key)
    if cached is not None:
        return str(cached)
    for candidate in interpreter_candidates(checkout):
        if _supports_uhb(candidate, checkout):
            _INTERPRETERS[key] = candidate
            return candidate
    _INTERPRETERS[key] = sys.executable  # nothing better: the log will say why
    return sys.executable


_INSTALLED: dict[str, Optional[str]] = {}


def installed_interpreter() -> Optional[str]:
    """The first interpreter that can import the installed ``uhb``, or ``None``.

    ``pip install uh-harness[web] uhb-harness`` is the documented installation and
    it creates no checkout. This is that case: the package is the proof.
    """
    if "answer" in _INSTALLED:
        return _INSTALLED["answer"]
    for candidate in interpreter_candidates(None):
        if _supports_uhb(candidate, None):
            _INSTALLED["answer"] = candidate
            return candidate
    _INSTALLED["answer"] = None
    return None


def _no_backend_message() -> str:
    """Three causes, three names, and the two ways out: what to install, where.

    "UHB unreachable" is a symptom. Without the paths that were looked at and the
    interpreters that were tried, the operator has nothing to act on.
    """
    looked = ", ".join(str(path) for path in candidate_checkouts()) or "(aucun chemin)"
    tried = ", ".join(interpreter_candidates(None)) or "(aucun)"
    configured = f" ni dans {ENV_PATH}" if os.environ.get(ENV_PATH) else ""
    return (
        "aucun backend UHB utilisable : aucun checkout (uhb/entrypoints/server.py) "
        f"trouvé dans {looked}{configured}, et aucun interpréteur ne peut importer "
        f"le paquet uhb (essayés : {tried}). Installe uhb-harness dans "
        "l'interpréteur d'UH (`pip install uhb-harness`), ou pose "
        f"{ENV_PATH} vers un checkout de UHB."
    )


def _log_tail(log: Path, lines: int = 3) -> str:
    """The child's last words: the only useful part of a failed spawn."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    kept = [line.strip() for line in text.splitlines() if line.strip()]
    return " | ".join(kept[-lines:])[:400]


def log_tail(lines: int = 5) -> str:
    """The UHB log's last lines, for a panel that has to explain a failure."""
    return _log_tail(_log_path(), lines)


@dataclass
class Spawned:
    """A UHB this process started: its child, its log, the way to stop it."""

    process: subprocess.Popen
    url: str
    log: Path
    #: ``None`` when UHB runs from an installed package instead of a checkout:
    #: there is no folder to name, and pretending otherwise would be a lie in the
    #: status panel.
    checkout: Optional[Path]

    @property
    def pid(self) -> int:
        return int(self.process.pid)

    def alive(self) -> bool:
        return self.process.poll() is None

    def stop(self, timeout: float = STOP_TIMEOUT) -> None:
        """Terminate the whole tree, then kill if it will not go. Never raises.

        Closing the job handle is what actually stops UHB: the launcher process
        in ``sys.executable`` is often a shim that re-execs the real interpreter,
        so terminating the child we hold leaves the *grandchild* - the one that
        binds the port - running. ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` kills
        every member, which is the whole tree.
        """
        job = _JOBS.pop(self.process.pid, None)
        if job:
            _close_job(job)
        if self.process.poll() is not None:
            return
        try:
            self.process.terminate()
            self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            try:
                self.process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:  # pragma: no cover - unkillable child
                pass
        except OSError:  # pragma: no cover - already gone
            pass


# --------------------------------------------------------------------------- #
# the one child per process
# --------------------------------------------------------------------------- #
_RUNNING: Optional[Spawned] = None
#: pid -> job handle. Held for the life of the window: closing it kills the child.
_JOBS: dict = {}


def running() -> Optional[Spawned]:
    return _RUNNING


def pid_file() -> Path:
    """Where a launched UHB is recorded, so another `uh web` can stop it.

    Without the file, a UHB started by a previous instance (or by the dream task,
    or by hand on the same port) was invisible: `ensure()` saw the port answering
    and returned "not mine", and "Quitter UH" could only stop a child of its own.
    """
    return uh_home() / "uhb.pid"


def record_pid(child: "Spawned", origin: str) -> None:
    try:
        path = pid_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"pid": child.pid, "url": child.url, "origin": origin, "at": time.time()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError:  # a read-only home must not fail a start
        pass


def _command_line(pid: int) -> str:
    """The command line of ``pid``, or "" when it cannot be read."""
    if os.name == "nt":
        try:
            import subprocess as _sp

            out = _sp.run(  # noqa: S603,S607 - fixed argv, no shell
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            return (out.stdout or "").strip()
        except Exception:  # noqa: BLE001 - a failed probe means "unknown", not "kill"
            return ""
    try:
        return (
            Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace").replace("\0", " ")
        )
    except OSError:
        return ""


def stop_recorded_hint() -> str:
    """``"pid 1234 (uh web 8765)"`` when a uid file exists, else ""."""
    path = pid_file()
    try:
        record = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return ""
    pid = int(record.get("pid") or 0)
    return f"pid {pid} ({record.get('origin') or 'origine inconnue'})" if pid else ""


def stop_recorded(timeout: float = STOP_TIMEOUT) -> bool:
    """Stop the UHB recorded in the pid file, whoever started it. Never raises.

    The command line is checked before the kill: a recycled pid must never cost an
    unrelated process. A UHB the user started by hand is only stopped when it was
    recorded by a `uh web` (the origin field), which is what "UH arrête ce que UH a
    démarré" means.
    """
    path = pid_file()
    if not path.is_file():
        return False
    try:
        record = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        path.unlink(missing_ok=True)
        return False
    pid = int(record.get("pid") or 0)
    if pid <= 0:
        path.unlink(missing_ok=True)
        return False
    command = _command_line(pid)
    if not command or "uhb" not in command.lower():
        # The pid now belongs to something else, or the process is already gone.
        path.unlink(missing_ok=True)
        return False
    try:
        if os.name == "nt":
            import subprocess as _sp

            _sp.run(  # noqa: S603,S607 - fixed argv, no shell
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=timeout,
            )
        else:
            os.kill(pid, 15)  # SIGTERM
    except Exception:  # noqa: BLE001 - best effort, the caller reports
        return False
    finally:
        path.unlink(missing_ok=True)
    return True


def ensure(
    enabled: bool = True,
    timeout: float = START_TIMEOUT,
    runner: Optional[Callable[[List[str], Path, Path], subprocess.Popen]] = None,
    checker: Optional[StatusCheck] = None,
    mode: Optional[str] = None,
) -> Optional[Spawned]:
    """Start UHB if it is neither running nor reachable. ``None`` means "not mine".

    ``None`` is returned - not an error - in three normal cases: the feature is
    disabled (``--no-uhb``), ``UH_UHB_URL`` points somewhere that is not loopback,
    or something already listens on the port. ``checker`` answers the *other*
    question - "is the child ready yet" - and is never used as the pre-check:
    a slow UHB must not be mistaken for a running one. Only a real attempt that fails raises
    :class:`SpawnError`, so the caller can print one line and keep going; that
    error names what was looked for (paths, interpreters) rather than a symptom.
    """
    global _RUNNING
    if not enabled:
        return None
    target = url()
    if target is None:
        return None
    if _RUNNING is not None and _RUNNING.alive():
        return _RUNNING
    check = checker or status_ok
    from . import setup as setup_mod

    if port_open(target):
        # Someone else's UHB, or a leftover: judge its own /status before use.
        try:
            refusal = setup_mod.runtime_refusal(probe_server=True)
        except Exception as exc:  # noqa: BLE001 - un doute ferme la porte
            raise SpawnError(
                f"compatibilité UHB illisible : GET /status impossible ({exc})"
            ) from exc
        if refusal:
            raise SpawnError(f"UHB incompatible : {refusal}")
        # A compatible UHB already listening: do not fight it - but do not adopt it in
        # silence either. A UHB from a previous session is an older backend behind a
        # newer UI, which is invisible until a route answers 404.
        recorded = stop_recorded_hint()
        if recorded:
            print(f"uh web: UHB déjà en écoute sur {target} ({recorded})", file=sys.stderr)
        else:
            print(
                f"uh web: UHB déjà en écoute sur {target}, non enregistré par cette "
                "installation (démarré à la main, par une session précédente ou par la "
                "tâche dream). UH l'utilise tel quel ; `uh web --quit-existing` arrête "
                "celui qu'il a lancé, ce pid reste à ta main.",
                file=sys.stderr,
            )
        return None  # do not fight it

    checkout = find_checkout()
    log = _log_path()
    if checkout is None:
        # No source tree. The documented installation is two wheels, and a wheel
        # has no folder containing ``uhb/entrypoints/server.py``: the installed
        # package being importable is the proof, and the child then runs from a
        # dedicated empty folder (see spawn_cwd) so neither the operator's files
        # nor UH's own package can come first on sys.path.
        python = installed_interpreter()
        if python is None:
            raise SpawnError(_no_backend_message())
    else:
        python = interpreter(checkout)
    try:
        refusal = setup_mod.runtime_refusal(python=python, checkout=checkout, probe_server=False)
    except Exception as exc:  # noqa: BLE001 - un doute sur la version ferme la porte
        raise SpawnError(f"compatibilité UHB illisible : lancement refusé ({exc})") from exc
    if refusal:
        raise SpawnError(f"UHB incompatible : lancement refusé. {refusal}")
    command = build_command(_port(target), checkout, mode, python=python)
    cwd = checkout if checkout is not None else spawn_cwd()
    spawn = runner or _spawn
    process = spawn(command, cwd, log)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = _log_tail(log)
            raise SpawnError(
                f"UHB exited during startup (code {process.returncode})"
                + (f": {tail}" if tail else f"; see {log}")
            )
        if check(target, 1.0):
            _RUNNING = Spawned(process=process, url=target, log=log, checkout=checkout)
            record_pid(_RUNNING, origin=f"uh web ({os.getpid()})")
            return _RUNNING
        time.sleep(0.1)

    # A UHB that never answered is not a UHB we keep running.
    Spawned(process=process, url=target, log=log, checkout=checkout).stop()
    raise SpawnError(f"UHB did not answer on {target} within {timeout:.0f}s; see {log}")


def _job_for(process: subprocess.Popen) -> Optional[int]:
    """Put the child in a job object that kills it when this process dies.

    ``finally`` handles Ctrl+C and a normal exit, but clicking the window's close
    button terminates the parent abruptly - Windows does not unwind Python. A job
    object with ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` closes that hole: the
    handle lives exactly as long as this process, and the kernel does the rest.

    Best effort: on a system that refuses the job (an old Windows, a restrictive
    policy), the child is simply not protected and the earlier ``finally`` still
    runs. Nothing here raises.
    """
    if os.name != "nt":  # pragma: no cover - Windows-only API
        return None
    try:
        import ctypes
        from ctypes import wintypes

        windll = getattr(ctypes, "WinDLL", None)  # absent hors Windows
        if windll is None:
            return None
        kernel32 = windll("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, with the one flag that matters.
        class Limits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", Limits),
                ("IoInfo", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
            job,
            9,
            ctypes.byref(info),
            ctypes.sizeof(info),  # 9 = ExtendedLimitInformation
        ):
            kernel32.CloseHandle(job)
            return None
        # ``_handle`` is the only way Popen exposes its process handle; the
        # attribute is private but stable across CPython versions on Windows.
        raw_handle = getattr(process, "_handle", None)
        if raw_handle is None or not kernel32.AssignProcessToJobObject(
            job, wintypes.HANDLE(raw_handle)
        ):
            kernel32.CloseHandle(job)
            return None
        return int(job)
    except Exception:  # noqa: BLE001 - the job is a belt, not the braces
        return None


def _close_job(handle: int) -> None:
    """Close a job handle: ``KILL_ON_JOB_CLOSE`` ends every process in it."""
    try:
        import ctypes

        windll = getattr(ctypes, "windll", None)  # absent hors Windows
        if windll is None:
            return
        windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    except Exception:  # noqa: BLE001 - best effort, the terminate() path follows
        pass


def _spawn(command: List[str], cwd: Path, log: Path) -> subprocess.Popen:
    handle = open(log, "ab")
    try:
        process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [windowless_interpreter(command[0]), *command[1:]],
            cwd=str(cwd),
            stdout=handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW,
            close_fds=True,
        )
    except OSError as exc:
        handle.close()
        raise SpawnError(f"cannot start UHB ({type(exc).__name__}: {exc})") from exc
    job = _job_for(process)
    if job:
        # Keep the handle for the lifetime of the child: closing it kills the job.
        _JOBS[process.pid] = job
    else:
        # Silent best effort is how "uhb.exe survived UH" gets reported: if the job
        # was refused, the parent's own exit is the only thing that stops UHB.
        print(
            "uh web: job object unavailable - UHB will only stop if UH exits cleanly",
            file=sys.stderr,
        )
    handle.close()
    return process


def stop_running(timeout: float = STOP_TIMEOUT) -> bool:
    """Stop the UHB this process started: ask it first, kill it only as a fallback.

    UHB owns the stopping policy (`POST /shutdown`: token, `confirm`, targets,
    verification), so UH must not keep a second one. The route is asked for
    `stop: ["self"]` — the same perimeter as before, nothing wider: a quit must
    not start tearing down the operator's containers or local services. The wide
    stop (`docker` + `local`) stays an explicit action of the interface.

    The fallback matters: an UHB older than the route, a token that was rotated,
    a caller from another user — all of them answer 401/404 or refuse to connect,
    and the process tree is still terminated exactly as it used to be.
    """
    global _RUNNING
    child, _RUNNING = _RUNNING, None
    stopped = False
    if request_shutdown():
        # 202 means "accepted", not "gone": wait for the port, or the next `uh web`
        # finds it answering and refuses to start its own.
        stopped = _wait_closed(SHUTDOWN_CLOSE_TIMEOUT)
    if child is not None:
        child.stop(timeout)
        stopped = True
    # An orphan from a previous instance (or the dream task) is recorded in the pid
    # file: the port answered, `ensure()` said "not mine", and nothing stopped it.
    if stop_recorded(timeout=timeout):
        stopped = True
    return stopped


def shutdown_token() -> str:
    """The operator's UHB token, or "" when there is none. Never logged, never raised."""
    from_env = os.environ.get(SHUTDOWN_TOKEN_ENV, "").strip()
    if from_env:
        return from_env
    configured = os.environ.get(SHUTDOWN_TOKEN_FILE_ENV, "").strip()
    path = Path(configured).expanduser() if configured else Path.home() / ".uhb" / "shutdown-token"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def operator_token() -> str:
    """The operator's UHB secret, or "" when there is none. Never created, never logged.

    Distinct de ``shutdown_token`` à dessein : pouvoir arrêter la pile ne doit pas
    donner le droit d'y exécuter du code. UH ne fabrique jamais ce secret — un secret
    qu'un programme écrit pour lui-même ne protège personne ; absent veut dire « UHB
    refusera », pas « on essaie quand même ».
    """
    from_env = os.environ.get(OPERATOR_TOKEN_ENV, "").strip()
    if from_env:
        return from_env
    configured = os.environ.get(OPERATOR_TOKEN_FILE_ENV, "").strip()
    path = Path(configured).expanduser() if configured else Path.home() / ".uhb" / "operator-token"
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        # Un fichier présent mais pas en UTF-8 vaut « pas de secret » : refuser
        # d'exécuter est le comportement voulu, planter sur une erreur de décodage ne
        # l'est pas — et `UnicodeDecodeError` n'est pas un `OSError`.
        return ""


def request_shutdown(
    url_value: Optional[str] = None,
    *,
    timeout: float = SHUTDOWN_ASK_TIMEOUT,
    client: Optional["httpx.Client"] = None,
) -> bool:
    """Ask UHB to stop itself. True only when it answered 202.

    No token, no request: the route answers 401 and logging that attempt would be
    noise. A refused or unreachable route is a False, never an exception — the
    caller falls back to the process tree.
    """
    import httpx

    base = (url_value or url() or "").rstrip("/")
    token = shutdown_token()
    if not base or not token:
        return False
    from .toolsets.uhb import _runtime_gate_refusal

    if _runtime_gate_refusal():
        return False
    headers = {"content-type": "application/json", "X-UHB-Token": token}
    body = {"confirm": True, "stop": ["self"]}
    try:
        if client is not None:
            response = client.post(f"{base}/shutdown", json=body, headers=headers)
        else:
            with httpx.Client(timeout=timeout) as http:
                response = http.post(f"{base}/shutdown", json=body, headers=headers)
    except httpx.HTTPError:
        return False
    return response.status_code == 202


def _wait_closed(timeout: float = SHUTDOWN_CLOSE_TIMEOUT) -> bool:
    """True once nothing answers on UHB's port any more."""
    target = url()
    if not target:
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not port_open(target):
            return True
        time.sleep(0.15)
    return not port_open(target)


__all__ = [
    "DEFAULT_URL",
    "ENV_PATH",
    "SHUTDOWN_ASK_TIMEOUT",
    "SHUTDOWN_CLOSE_TIMEOUT",
    "SpawnError",
    "Spawned",
    "build_command",
    "candidate_checkouts",
    "ensure",
    "find_checkout",
    "installed_interpreter",
    "operator_token",
    "port_open",
    "request_shutdown",
    "running",
    "shutdown_token",
    "status_ok",
    "stop_running",
    "url",
]
