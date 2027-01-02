"""Ticket #196: UH/UHB compatibility, `uh setup --full` and consent."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from uh import cli
from uh import setup as setup_mod

ROOT = Path(__file__).resolve().parents[1]


def _write_fake_uhb_package(root: Path, version: str, *, approval_policy: int | None = 2) -> None:
    """A fake importable ``uhb`` with its own dist-info, independent of site-packages."""
    (root / "uhb").mkdir(parents=True, exist_ok=True)
    (root / "uhb" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    # GO103-B : la sonde lit désormais uhb.core.contract.APPROVAL_POLICY dans le
    # sous-processus ; un faux paquet sans contrat serait justement refusé.
    (root / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (root / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    contract = "# fake contract\n" + (
        f"APPROVAL_POLICY = {approval_policy}\n" if approval_policy is not None else ""
    )
    (root / "uhb" / "core" / "contract.py").write_text(contract, encoding="utf-8")
    dist = root / f"uhb_harness-{version}.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: uhb-harness\nVersion: {version}\n",
        encoding="utf-8",
    )


def _make_python_env(root: Path, name: str, version: str | None = None) -> tuple[Path, Path]:
    """A real, offline virtualenv; optionally with a fake importable ``uhb``."""
    env = root / name
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(env)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    executable = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    found = subprocess.run(
        [
            str(executable),
            "-c",
            "import sysconfig; print(sysconfig.get_path('purelib'))",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    site = Path(found.stdout.strip())
    if version is not None:
        _write_fake_uhb_package(site, version)
    return executable, site


def _no_server_no_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )


def _spy_probes(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    probes: list[str | None] = []
    original = setup_mod.probe_installed_uhb

    def spy(python: str | None = None, **kwargs: Any):
        probes.append(python)
        return original(python, **kwargs)

    monkeypatch.setattr(setup_mod, "probe_installed_uhb", spy)
    return probes


def test_resolve_setup_interpreter_honors_override_without_package(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target, _ = _make_python_env(tmp_path, "uhb-empty")
    monkeypatch.setenv("UH_UHB_PYTHON", str(target))
    monkeypatch.setattr(
        "uh.uhb_spawn.installed_interpreter",
        lambda: (_ for _ in ()).throw(AssertionError("le paquet ne doit pas décider")),
    )
    assert setup_mod.resolve_setup_interpreter() == str(target)
    assert setup_mod.probe_installed_uhb(str(target)).present is False


def test_setup_uses_the_override_interpreter_when_uhb_is_installed_there(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    other, _ = _make_python_env(tmp_path, "uh-other", "0.3.9")
    target, _ = _make_python_env(tmp_path, "uhb-target", "0.4.0")
    monkeypatch.setenv("UH_UHB_PYTHON", str(target))
    _no_server_no_checkout(monkeypatch)
    probes = _spy_probes(monkeypatch)
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 0
    assert "0.4.0" in captured.out
    assert "commande proposée" not in captured.out
    assert called == []
    assert probes and all(python == str(target) for python in probes)
    assert str(other) not in probes
    assert str(target) != sys.executable


def test_setup_proposes_installation_in_the_empty_override_interpreter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    other, other_site = _make_python_env(tmp_path, "uh-other", "0.4.0")
    target, target_site = _make_python_env(tmp_path, "uhb-empty")
    monkeypatch.setenv("UH_UHB_PYTHON", str(target))
    _no_server_no_checkout(monkeypatch)
    probes = _spy_probes(monkeypatch)
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    code = cli.main(["setup"])
    captured = capsys.readouterr()
    assert code == 0
    assert "UHB absent" in captured.out
    assert f"{target} -m pip install" in captured.out
    assert called == []
    assert probes and all(python == str(target) for python in probes)
    assert str(other) not in probes
    assert not (target_site / "uhb").exists()
    assert (other_site / "uhb").exists()


def test_setup_full_installs_then_verifies_in_the_override_interpreter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    other, other_site = _make_python_env(tmp_path, "uh-other", "0.4.0")
    target, target_site = _make_python_env(tmp_path, "uhb-empty")
    monkeypatch.setenv("UH_UHB_PYTHON", str(target))
    _no_server_no_checkout(monkeypatch)
    probes = _spy_probes(monkeypatch)
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(list(command))
        _write_fake_uhb_package(target_site, "0.4.0")
        return 0, "Successfully installed uhb-harness-0.4.0", ""

    monkeypatch.setattr(setup_mod, "run_command", fake_run)
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 0
    assert commands == [[str(target), "-m", "pip", "install", "uhb-harness>=0.4.0,<1.0.0"]]
    assert all(python == str(target) for python in probes)
    assert str(other) not in probes
    assert "installation terminée" in captured.out
    assert "Successfully installed" in captured.out
    assert (target_site / "uhb").exists()
    assert setup_mod.probe_installed_uhb(str(other)).version == "0.4.0"


def test_setup_fails_closed_on_an_invalid_override_without_installing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    missing = tmp_path / "missing-python"
    monkeypatch.setenv("UH_UHB_PYTHON", str(missing))
    _no_server_no_checkout(monkeypatch)
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    with pytest.raises(setup_mod.SetupInterpreterError):
        setup_mod.resolve_setup_interpreter()
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 1
    assert called == []
    assert "UH_UHB_PYTHON" in captured.err
    assert "fail-closed" in captured.err


def test_setup_fails_closed_on_an_override_python_below_the_floor(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    target, _ = _make_python_env(tmp_path, "uhb-old-python")
    monkeypatch.setenv("UH_UHB_PYTHON", str(target))
    monkeypatch.setattr(setup_mod, "_probe_python_version", lambda executable, timeout=10.0: (3, 9))
    _no_server_no_checkout(monkeypatch)
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    with pytest.raises(setup_mod.SetupInterpreterError) as caught:
        setup_mod.resolve_setup_interpreter()
    assert "3.9" in str(caught.value) and ">=3.10" in str(caught.value)
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 1
    assert called == []
    assert "3.9" in captured.err and ">=3.10" in captured.err


def test_resolve_setup_interpreter_without_override_follows_uhb_spawn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.delenv("UH_UHB_PYTHON", raising=False)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: "/fake/uhb/python")
    assert setup_mod.resolve_setup_interpreter() == "/fake/uhb/python"
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: None)
    assert setup_mod.resolve_setup_interpreter() == sys.executable

    target, _ = _make_python_env(tmp_path, "uhb-spawn-selected")
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: str(target))
    _no_server_no_checkout(monkeypatch)
    probes = _spy_probes(monkeypatch)
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    code = cli.main(["setup"])
    captured = capsys.readouterr()
    assert code == 0
    assert f"{target} -m pip install" in captured.out
    assert called == []
    assert probes and all(python == str(target) for python in probes)


def test_resolve_setup_interpreter_fails_closed_when_uhb_spawn_raises(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("UH_UHB_PYTHON", raising=False)

    def broken() -> None:
        raise RuntimeError("sonde installed_interpreter cassée")

    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", broken)
    with pytest.raises(setup_mod.SetupInterpreterError) as caught:
        setup_mod.resolve_setup_interpreter()
    assert "RuntimeError" in str(caught.value)
    assert "fail-closed" in str(caught.value)

    _no_server_no_checkout(monkeypatch)
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 1
    assert called == []
    assert "RuntimeError" in captured.err
    assert "fail-closed" in captured.err


def test_setup_in_pipx_environment_installs_into_the_override_interpreter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    target, target_site = _make_python_env(tmp_path, "uhb-pipx-override")
    monkeypatch.setenv("UH_UHB_PYTHON", str(target))
    monkeypatch.setattr(setup_mod, "is_pipx_environment", lambda prefix=None: True)
    _no_server_no_checkout(monkeypatch)
    probes = _spy_probes(monkeypatch)
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(list(command))
        _write_fake_uhb_package(target_site, "0.4.0")
        return 0, "Successfully installed uhb-harness-0.4.0", ""

    monkeypatch.setattr(setup_mod, "run_command", fake_run)
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 0
    assert commands == [[str(target), "-m", "pip", "install", "uhb-harness>=0.4.0,<1.0.0"]]
    assert "inject" not in " ".join(commands[0])
    assert all(python == str(target) for python in probes)
    assert "installation terminée" in captured.out


def test_setup_in_pipx_environment_keeps_pipx_inject_for_uh_itself(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("UH_UHB_PYTHON", raising=False)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(setup_mod, "is_pipx_environment", lambda prefix=None: True)
    monkeypatch.setattr(setup_mod.shutil, "which", lambda name: "/fake/bin/pipx")
    _no_server_no_checkout(monkeypatch)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    code = cli.main(["setup"])
    captured = capsys.readouterr()
    assert code == 0
    assert "/fake/bin/pipx inject uh-harness" in captured.out
    assert f"{sys.executable} -m pip" not in captured.out
    assert called == []


def test_version_range_is_fail_closed() -> None:
    assert setup_mod.parse_version("0.4.0") == (0, 4, 0)
    assert setup_mod.parse_version("v0.4") == (0, 4, 0)
    assert setup_mod.parse_version("not-a-version") is None
    assert setup_mod.version_supported("0.4.0") is True
    assert setup_mod.version_supported("0.9.9") is True
    assert setup_mod.version_supported("0.3.9") is False
    assert setup_mod.version_supported("1.0.0") is False
    assert setup_mod.version_supported("") is False
    assert setup_mod.version_supported(None) is False


def test_assess_names_detected_and_expected_versions() -> None:
    ok, message = setup_mod.assess(
        setup_mod.UhbStatus(approval_policy=2, present=True, version="0.4.0", source="interpreter")
    )
    assert ok and "0.4.0" in message and ">=0.4.0,<1.0.0" in message

    ok, message = setup_mod.assess(
        setup_mod.UhbStatus(approval_policy=2, present=True, version="0.3.9", source="interpreter")
    )
    assert not ok
    assert "0.3.9" in message and "attendu" in message and ">=0.4.0,<1.0.0" in message

    ok, message = setup_mod.assess(
        setup_mod.UhbStatus(approval_policy=2, present=True, version=None, source="checkout")
    )
    assert not ok and "illisible" in message

    ok, message = setup_mod.assess(
        setup_mod.UhbStatus(approval_policy=2, present=True, version="0.4.0", source="interpreter"),
        python_version=(3, 9),
    )
    assert not ok and "Python 3.9" in message and ">=3.10" in message

    ok, message = setup_mod.assess(setup_mod.UhbStatus(approval_policy=2, present=False))
    assert not ok and "absent" in message and ">=0.4.0,<1.0.0" in message


def test_probe_installed_uses_the_uh_interpreter_and_neutral_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = "UHB_VERSION=0.4.0\n"
        stderr = ""

    def fake_run(command, **kwargs):
        seen.append(command)
        assert kwargs.get("cwd")
        assert kwargs.get("encoding") == "utf-8"
        return Done()

    monkeypatch.setattr(setup_mod.subprocess, "run", fake_run)
    status = setup_mod.probe_installed_uhb("/fake/python")
    assert status.present and status.version == "0.4.0"
    assert status.source == "interpreter" and status.compatible
    assert seen[0][0] == "/fake/python" and seen[0][1] == "-c" and "import uhb" in seen[0][2]


def test_probe_installed_reports_missing_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        returncode = 1
        stdout = ""
        stderr = "ModuleNotFoundError: No module named 'uhb'"

    monkeypatch.setattr(setup_mod.subprocess, "run", lambda *a, **k: Done())
    status = setup_mod.probe_installed_uhb("/fake/python")
    assert not status.present
    assert "No module named 'uhb'" in status.detail


def test_probe_checkout_reads_the_version_without_import(tmp_path: Path) -> None:
    checkout = tmp_path / "uhb-checkout"
    (checkout / "uhb").mkdir(parents=True)
    (checkout / "uhb" / "__init__.py").write_text('__version__ = "0.4.0"\n', encoding="utf-8")
    (checkout / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (checkout / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (checkout / "uhb" / "core" / "contract.py").write_text(
        "APPROVAL_POLICY = 2\n", encoding="utf-8"
    )
    status = setup_mod.probe_checkout_uhb(checkout)
    assert status.present and status.source == "checkout"
    assert status.version == "0.4.0" and status.compatible

    (checkout / "uhb" / "__init__.py").write_text('__version__ = "0.3.0"\n', encoding="utf-8")
    old = setup_mod.probe_checkout_uhb(checkout)
    assert old.present and not old.compatible


def test_probe_installed_reads_a_real_package_without_network(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    site = tmp_path / "fake-site"
    _write_fake_uhb_package(site, "0.4.0")
    monkeypatch.setenv("PYTHONPATH", str(site))
    status = setup_mod.probe_installed_uhb(sys.executable, cwd=tmp_path)
    assert status.present and status.version == "0.4.0" and status.compatible

    old_site = tmp_path / "fake-site-old"
    _write_fake_uhb_package(old_site, "0.3.9")
    monkeypatch.setenv("PYTHONPATH", str(old_site))
    old = setup_mod.probe_installed_uhb(sys.executable, cwd=tmp_path)
    assert old.present and not old.compatible


def test_install_command_uses_pipx_inject_for_a_pipx_venv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipx_prefix = tmp_path / "pipx" / "venvs" / "uh-harness"
    monkeypatch.setattr(setup_mod.shutil, "which", lambda name: "/fake/bin/pipx")
    command = setup_mod.install_command(prefix=str(pipx_prefix))
    assert command == [
        "/fake/bin/pipx",
        "inject",
        "uh-harness",
        "uhb-harness>=0.4.0,<1.0.0",
    ]
    assert setup_mod.is_pipx_environment(str(pipx_prefix)) is True

    monkeypatch.setattr(setup_mod.shutil, "which", lambda name: None)
    fallback = setup_mod.install_command(prefix=str(pipx_prefix))
    assert fallback == ["pipx", "inject", "uh-harness", "uhb-harness>=0.4.0,<1.0.0"]

    monkeypatch.setattr(
        setup_mod.shutil,
        "which",
        lambda name: (_ for _ in ()).throw(AssertionError("PATH ne doit pas être sondé")),
    )
    explicit = setup_mod.install_command(prefix=str(pipx_prefix), pipx="pipx")
    assert explicit == ["pipx", "inject", "uh-harness", "uhb-harness>=0.4.0,<1.0.0"]

    python_command = setup_mod.install_command(
        prefix=str(tmp_path / ".venv"), python="/fake/python"
    )
    assert python_command == [
        "/fake/python",
        "-m",
        "pip",
        "install",
        "uhb-harness>=0.4.0,<1.0.0",
    ]


def test_install_command_uses_selected_python_when_it_differs_from_pipx_uh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipx_prefix = tmp_path / "pipx" / "venvs" / "uh-harness"
    monkeypatch.setattr(
        setup_mod.shutil,
        "which",
        lambda name: (_ for _ in ()).throw(
            AssertionError("pipx ne doit pas être sondé pour un autre interpréteur")
        ),
    )
    command = setup_mod.install_command(prefix=str(pipx_prefix), python="/other/venv/bin/python")
    assert command == [
        "/other/venv/bin/python",
        "-m",
        "pip",
        "install",
        "uhb-harness>=0.4.0,<1.0.0",
    ]
    upgraded = setup_mod.install_command(
        prefix=str(pipx_prefix), python="/other/venv/bin/python", upgrade=True
    )
    assert upgraded == [
        "/other/venv/bin/python",
        "-m",
        "pip",
        "install",
        "-U",
        "uhb-harness>=0.4.0,<1.0.0",
    ]


def test_install_command_keeps_pipx_inject_when_python_is_uh_itself(
    tmp_path: Path,
) -> None:
    pipx_prefix = tmp_path / "pipx" / "venvs" / "uh-harness"
    command = setup_mod.install_command(
        prefix=str(pipx_prefix),
        python=str(Path(sys.executable)),
        pipx="/fake/pipx",
        upgrade=True,
    )
    assert command == [
        "/fake/pipx",
        "inject",
        "--force",
        "uh-harness",
        "uhb-harness>=0.4.0,<1.0.0",
    ]


def test_pipx_home_also_routes_installation_through_pipx(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "pipx-home"
    prefix = home / "venvs" / "uh-harness"
    monkeypatch.setenv("PIPX_HOME", str(home))
    assert setup_mod.is_pipx_environment(str(prefix)) is True
    assert setup_mod.install_command(prefix=str(prefix), pipx="/fake/pipx") == [
        "/fake/pipx",
        "inject",
        "uh-harness",
        "uhb-harness>=0.4.0,<1.0.0",
    ]


def test_upgrade_command_uses_pip_update_or_pipx_force(tmp_path: Path) -> None:
    assert setup_mod.install_command(upgrade=True, python="/fake/python") == [
        "/fake/python",
        "-m",
        "pip",
        "install",
        "-U",
        "uhb-harness>=0.4.0,<1.0.0",
    ]
    pipx_prefix = tmp_path / "pipx" / "venvs" / "uh-harness"
    assert setup_mod.install_command(prefix=str(pipx_prefix), pipx="/fake/pipx", upgrade=True) == [
        "/fake/pipx",
        "inject",
        "--force",
        "uh-harness",
        "uhb-harness>=0.4.0,<1.0.0",
    ]


def test_probe_prefers_package_metadata_over_dunder_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    old = tmp_path / "metadata-old"
    (old / "uhb").mkdir(parents=True)
    (old / "uhb" / "__init__.py").write_text('__version__ = "0.4.0"\n', encoding="utf-8")
    (old / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (old / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (old / "uhb" / "core" / "contract.py").write_text("APPROVAL_POLICY = 2\n", encoding="utf-8")
    dist = old / "uhb_harness-0.3.9.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: uhb-harness\nVersion: 0.3.9\n", encoding="utf-8"
    )
    monkeypatch.setenv("PYTHONPATH", str(old))
    status = setup_mod.probe_installed_uhb(sys.executable, cwd=tmp_path)
    assert status.version == "0.3.9", "the package metadata is the source of truth"
    assert status.present and not status.compatible

    new = tmp_path / "metadata-new"
    (new / "uhb").mkdir(parents=True)
    (new / "uhb" / "__init__.py").write_text('__version__ = "0.3.9"\n', encoding="utf-8")
    (new / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (new / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (new / "uhb" / "core" / "contract.py").write_text("APPROVAL_POLICY = 2\n", encoding="utf-8")
    dist_new = new / "uhb_harness-0.4.0.dist-info"
    dist_new.mkdir()
    (dist_new / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: uhb-harness\nVersion: 0.4.0\n", encoding="utf-8"
    )
    monkeypatch.setenv("PYTHONPATH", str(new))
    newer = setup_mod.probe_installed_uhb(sys.executable, cwd=tmp_path)
    assert newer.version == "0.4.0" and newer.compatible


def _loopback_gate(
    monkeypatch: pytest.MonkeyPatch,
    *,
    port_open: bool,
    status: Any = None,
    status_error: Exception | None = None,
):
    """Patch the runtime gate seams and return the recorded /status URLs."""
    calls: list[str] = []
    monkeypatch.setattr(setup_mod, "_uhb_url", lambda: "http://127.0.0.1:8101")
    monkeypatch.setattr(setup_mod, "_port_open", lambda url: port_open)

    def fake_get(url: str):
        calls.append(f"{url}/status")
        if status_error is not None:
            raise status_error
        return status

    monkeypatch.setattr(setup_mod, "_http_get_status", fake_get)
    setup_mod.invalidate_runtime_cache()
    return calls


class _StatusAnswer:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_runtime_refusal_allows_compatible_checkout_despite_old_installed_package(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _loopback_gate(monkeypatch, port_open=False)
    checkout = tmp_path / "uhb-new"
    (checkout / "uhb").mkdir(parents=True)
    (checkout / "uhb" / "__init__.py").write_text('__version__ = "0.4.0"\n', encoding="utf-8")
    (checkout / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (checkout / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (checkout / "uhb" / "core" / "contract.py").write_text(
        "APPROVAL_POLICY = 2\n", encoding="utf-8"
    )
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: checkout)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        ),
    )
    assert setup_mod.runtime_refusal() == ""
    assert calls == []


def test_runtime_refusal_refuses_an_already_running_old_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    status = _StatusAnswer(200, {"status": "ok", "version": "0.3.9"})
    calls = _loopback_gate(monkeypatch, port_open=True, status=status)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    refusal = setup_mod.runtime_refusal()
    assert "0.3.9" in refusal and "incompatible" in refusal
    assert calls == ["http://127.0.0.1:8101/status"]


def test_runtime_refusal_allows_a_running_compatible_server_without_any_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    status = _StatusAnswer(200, {"status": "ok", "version": "0.4.0", "approval_policy": 2})
    calls = _loopback_gate(monkeypatch, port_open=True, status=status)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    assert setup_mod.runtime_refusal() == ""
    assert calls == ["http://127.0.0.1:8101/status"]


def test_runtime_refusal_fails_closed_when_server_status_is_silent_or_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _loopback_gate(
        monkeypatch,
        port_open=True,
        status_error=TimeoutError("status muet"),
    )
    refusal = setup_mod.runtime_refusal()
    assert "GET /status" in refusal and "muet" in refusal

    status = _StatusAnswer(200, {"status": "ok"})
    _loopback_gate(monkeypatch, port_open=True, status=status)
    refusal = setup_mod.runtime_refusal()
    assert "GET /status" in refusal and "version" in refusal


def test_runtime_cache_is_invalidated_by_setup_full_update(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    state = {
        "status": setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        )
    }
    monkeypatch.setattr(setup_mod, "probe_installed_uhb", lambda python=None: state["status"])
    assert "0.3.9" in setup_mod.runtime_refusal()  # cached refusal

    def fake_run(command, **kwargs):
        state["status"] = setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.4.0", source="interpreter"
        )
        return 0, "Successfully installed uhb-harness", ""

    monkeypatch.setattr(setup_mod, "run_command", fake_run)
    monkeypatch.setattr(setup_mod, "install_command", lambda **k: ["pip", "install", "-U", "x"])
    code = cli.main(["setup", "--full", "--yes"])
    capsys.readouterr()
    assert code == 0
    assert setup_mod.runtime_refusal() == "", "the update must drop the stale refusal"
    assert calls == []


def test_runtime_refusal_blocks_an_incompatible_detected_uhb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        ),
    )
    detail = setup_mod.runtime_refusal()
    assert "0.3.9" in detail and "incompatible" in detail


def test_spawn_refuses_an_incompatible_checkout_without_running_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uh import uhb_spawn

    root = tmp_path / "uhb-old"
    (root / "uhb" / "entrypoints").mkdir(parents=True)
    (root / "uhb" / "entrypoints" / "server.py").write_text("", encoding="utf-8")
    (root / "uhb" / "__init__.py").write_text('__version__ = "0.3.9"\n', encoding="utf-8")
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setenv("UH_UHB_URL", "http://127.0.0.1:8101")
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    monkeypatch.setattr(uhb_spawn, "_RUNNING", None)
    launched: list = []
    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn.ensure(runner=lambda *a: launched.append(a))
    assert "0.3.9" in str(caught.value) and "incompatible" in str(caught.value)
    assert launched == [], "an incompatible UHB must never be launched"


def test_spawn_refuses_an_incompatible_installed_package_without_running_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uh import uhb_spawn

    monkeypatch.setenv("UH_UHB_URL", "http://127.0.0.1:8101")
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    monkeypatch.setattr(uhb_spawn, "_RUNNING", None)
    monkeypatch.setattr(uhb_spawn, "candidate_checkouts", lambda: [])
    monkeypatch.setattr(uhb_spawn, "installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None, **kwargs: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        ),
    )
    launched: list = []
    with pytest.raises(uhb_spawn.SpawnError) as caught:
        uhb_spawn.ensure(runner=lambda *a: launched.append(a))
    assert "0.3.9" in str(caught.value)
    assert launched == []


def test_spawn_uses_compatible_checkout_even_if_installed_package_is_old(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uh import uhb_spawn

    root = tmp_path / "uhb-new"
    (root / "uhb" / "entrypoints").mkdir(parents=True)
    (root / "uhb" / "entrypoints" / "server.py").write_text("", encoding="utf-8")
    (root / "uhb" / "__init__.py").write_text('__version__ = "0.4.0"\n', encoding="utf-8")
    (root / "uhb" / "core").mkdir(parents=True, exist_ok=True)
    (root / "uhb" / "core" / "__init__.py").write_text("", encoding="utf-8")
    (root / "uhb" / "core" / "contract.py").write_text("APPROVAL_POLICY = 2\n", encoding="utf-8")
    monkeypatch.setenv(uhb_spawn.ENV_PATH, str(root))
    monkeypatch.setenv("UH_UHB_URL", "http://127.0.0.1:8101")
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(uhb_spawn, "port_open", lambda *a, **k: False)
    monkeypatch.setattr(uhb_spawn, "_RUNNING", None)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        ),
    )
    setup_mod.invalidate_runtime_cache()

    class Proc:
        pid = 4242

        def poll(self):
            return None

    launches: list[list[str]] = []

    def runner(command, cwd, log):
        launches.append(list(command))
        return Proc()

    started = uhb_spawn.ensure(runner=runner, checker=lambda url, timeout: True)
    assert started is not None
    assert len(launches) == 1, "the compatible checkout is still launched"
    assert "--port" in launches[0] and "8101" in launches[0]


def test_client_never_calls_an_incompatible_uhb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    from uh.toolsets import uhb as uhb_mod

    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        ),
    )
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, json={"status": "ok", "version": "0.3.9"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = uhb_mod.Uhbtoolset("http://127.0.0.1:8101", client=client).call("uhb_status", {})
    assert requests == [], "no HTTP request may reach an incompatible UHB"
    assert result["reason"] == "compatibility" and "0.3.9" in result["error"]

    assert uhb_mod.probe("http://127.0.0.1:8101", client=client) is False
    assert requests == []


def test_client_still_calls_a_compatible_uhb(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from uh.toolsets import uhb as uhb_mod

    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.4.0", source="interpreter"
        ),
    )
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, json={"status": "ok", "version": "0.4.0", "mode": "chat"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = uhb_mod.Uhbtoolset("http://127.0.0.1:8101", client=client).call("uhb_status", {})
    assert requests == ["http://127.0.0.1:8101/status"]
    assert result["connected"] is True


def test_other_uhb_clients_are_gated_before_http(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from uh import machine_client, memory_actions, uhb_runs

    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter"
        ),
    )
    monkeypatch.setenv("UH_UHB_URL", "http://127.0.0.1:8101")
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(machine_client.MachineUnavailable) as caught:
        machine_client.scan(client=client)
    assert "0.3.9" in str(caught.value) and requests == []

    runs = uhb_runs.status()
    assert runs["ok"] is False and "0.3.9" in runs["reason"] and requests == []

    memory_actions.set_client_factory(lambda timeout: (_ for _ in ()).throw(AssertionError))
    try:
        assert memory_actions.rag_status("http://127.0.0.1:8101")["status"] == 503
        assert memory_actions.rag_reload("http://127.0.0.1:8101")["status"] == 503
        assert memory_actions.siyuan_blocks("http://127.0.0.1:8101")["status"] == 503
    finally:
        memory_actions.set_client_factory(None)
    assert requests == []


def test_setup_reports_an_update_command_for_an_incompatible_uhb_without_installing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter", path="py"
        ),
    )
    monkeypatch.setattr(
        setup_mod,
        "run_command",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("installation appelée")),
    )
    code = cli.main(["setup"])
    captured = capsys.readouterr()
    assert code == 1
    assert "0.3.9" in captured.out and "attendu" in captured.out
    assert "commande de mise à jour proposée" in captured.out
    assert "-m pip install -U" in captured.out
    assert "relancez avec `uh setup --full` pour mettre à jour UHB" in captured.out
    assert "aucun appel à UHB" in captured.err


def test_setup_full_refuses_update_without_yes_or_consent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter", path="py"
        ),
    )
    monkeypatch.setattr(setup_mod, "install_command", lambda **k: ["pip", "install", "-U", "x"])
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    code = cli.main(["setup", "--full"])
    captured = capsys.readouterr()
    assert code == 1
    assert called == []
    assert "consentement explicite requis" in captured.err


def test_setup_full_updates_an_incompatible_uhb_after_consent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    old = setup_mod.UhbStatus(
        approval_policy=2, present=True, version="0.3.9", source="interpreter"
    )
    new = setup_mod.UhbStatus(
        approval_policy=2, present=True, version="0.4.0", source="interpreter"
    )
    probes = iter([old, new])
    monkeypatch.setattr(setup_mod, "probe_installed_uhb", lambda python=None: next(probes))
    monkeypatch.setattr(
        setup_mod,
        "install_command",
        lambda **kwargs: (
            [
                "pipx",
                "inject",
                "--force",
                "uh-harness",
                "uhb-harness>=0.4.0,<1.0.0",
            ]
            if kwargs.get("upgrade")
            else ["bad-command"]
        ),
    )
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return 0, "Successfully installed uhb-harness", ""

    monkeypatch.setattr(setup_mod, "run_command", fake_run)
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 0
    assert calls == [["pipx", "inject", "--force", "uh-harness", "uhb-harness>=0.4.0,<1.0.0"]]
    assert "mise à jour terminée" in captured.out
    assert "Successfully installed" in captured.out


def test_setup_full_update_declined_keeps_uh_usable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter", path="py"
        ),
    )
    monkeypatch.setattr(setup_mod, "install_command", lambda **k: ["pip", "install", "-U", "x"])
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))

    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Tty(""))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    code = cli.main(["setup", "--full"])
    captured = capsys.readouterr()
    assert code == 0
    assert called == []
    assert "mise à jour refusée" in captured.out and "UH reste utilisable" in captured.out


def test_setup_full_non_interactive_without_yes_never_installs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path))
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod, "install_command", lambda **k: ["python", "-m", "pip", "install", "x"]
    )
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    code = cli.main(["setup", "--full"])
    captured = capsys.readouterr()
    assert code == 1
    assert called == []
    assert "consentement explicite requis" in captured.err


def test_setup_full_no_answer_keeps_uh_usable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path))
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(approval_policy=2, present=False),
    )
    monkeypatch.setattr(
        setup_mod, "install_command", lambda **k: ["python", "-m", "pip", "install", "x"]
    )
    called: list[Any] = []
    monkeypatch.setattr(setup_mod, "run_command", lambda *a, **k: called.append(a) or (0, "", ""))

    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Tty(""))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    code = cli.main(["setup", "--full"])
    captured = capsys.readouterr()
    assert code == 0
    assert called == []
    assert "installation refusée" in captured.out and "UH reste utilisable" in captured.out


def test_setup_full_installs_after_yes_then_verifies(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path))
    _loopback_gate(monkeypatch, port_open=False)
    absent = setup_mod.UhbStatus(approval_policy=2, present=False)
    compatible = setup_mod.UhbStatus(
        approval_policy=2, present=True, version="0.4.0", source="interpreter"
    )
    monkeypatch.setattr(setup_mod, "probe_installed_uhb", lambda python=None: absent)
    monkeypatch.setattr(setup_mod, "probe_checkout_uhb", lambda checkout=None: absent)
    monkeypatch.setattr(
        setup_mod,
        "install_command",
        lambda **k: ["pipx", "inject", "uh-harness", "uhb-harness>=0.4.0,<1.0.0"],
    )
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return 0, "Successfully installed uhb-harness", ""

    monkeypatch.setattr(setup_mod, "run_command", fake_run)
    # The post-install probe is the second call.
    probes = iter([absent, compatible])
    monkeypatch.setattr(setup_mod, "probe_installed_uhb", lambda python=None: next(probes))
    code = cli.main(["setup", "--full", "--yes"])
    captured = capsys.readouterr()
    assert code == 0
    assert calls == [["pipx", "inject", "uh-harness", "uhb-harness>=0.4.0,<1.0.0"]]
    assert "Successfully installed" in captured.out
    assert "installation terminée" in captured.out


def test_setup_treats_a_compatible_checkout_as_compatible_despite_old_package(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.4.0", source="checkout", path="checkout"
        ),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter", path="py"
        ),
    )
    monkeypatch.setattr(
        setup_mod,
        "run_command",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("installation appelée")),
    )
    code = cli.main(["setup"])
    captured = capsys.readouterr()
    assert code == 0
    assert "0.4.0" in captured.out and "checkout" in captured.out
    assert "incompatible" not in captured.out
    assert "incompatible" not in captured.err
    assert "commande de mise à jour" not in captured.out


def test_setup_prefers_a_running_compatible_server_over_checkout_and_package(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = _StatusAnswer(200, {"status": "ok", "version": "0.4.0", "approval_policy": 2})
    calls = _loopback_gate(monkeypatch, port_open=True, status=status)
    monkeypatch.setattr(
        setup_mod,
        "probe_checkout_uhb",
        lambda checkout=None: (_ for _ in ()).throw(AssertionError("checkout sondé")),
    )
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: (_ for _ in ()).throw(AssertionError("paquet sondé")),
    )
    installed: list[Any] = []
    monkeypatch.setattr(
        setup_mod, "run_command", lambda *a, **k: installed.append(a) or (0, "", "")
    )
    code = cli.main(["setup"])
    captured = capsys.readouterr()
    assert code == 0
    assert "serveur UHB" in captured.out and "0.4.0" in captured.out
    assert installed == []
    assert calls == ["http://127.0.0.1:8101/status"]


def test_runtime_verdict_exposes_an_explicit_absent_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: None)
    verdict = setup_mod.runtime_verdict()
    assert verdict.compatible is True
    assert verdict.state == "absent"
    assert verdict.source == "absent"
    assert verdict.detail.startswith("UHB absent")


def test_doctor_uses_the_explicit_absent_state_not_the_detail_prefix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path))
    monkeypatch.setattr(
        setup_mod,
        "runtime_verdict",
        lambda *a, **k: setup_mod.RuntimeVerdict(
            True, "absent", "UHB non installé (formulation libre)", "absent"
        ),
    )
    monkeypatch.setattr(cli, "_probe_ollama", lambda timeout=1.5: (False, "down"))
    code = cli.main(["doctor"])
    captured = capsys.readouterr()
    assert code == 0
    assert "[INFO] uhb" in captured.out
    assert "UHB non installé" in captured.out


def test_doctor_fails_on_an_incompatible_uhb(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path))
    _loopback_gate(monkeypatch, port_open=False)
    monkeypatch.setattr("uh.uhb_spawn.find_checkout", lambda: None)
    monkeypatch.setattr("uh.uhb_spawn.installed_interpreter", lambda: sys.executable)
    monkeypatch.setattr(
        setup_mod,
        "probe_installed_uhb",
        lambda python=None: setup_mod.UhbStatus(
            approval_policy=2, present=True, version="0.3.9", source="interpreter", path="py"
        ),
    )
    monkeypatch.setattr(cli, "_probe_ollama", lambda timeout=1.5: (False, "down"))
    code = cli.main(["doctor"])
    assert code == 1


def test_compatibility_doc_and_ci_matrix_cover_the_same_versions() -> None:
    doc = (ROOT / "docs" / "COMPATIBILITY.md").read_text(encoding="utf-8")
    for version in ("3.10", "3.11", "3.12", "3.13", ">=0.4.0,<1.0.0"):
        assert version in doc
    assert "GET /status" in doc and "RUNTIME_CACHE_TTL" in doc and "5 seconds" in doc
    assert 0 < setup_mod.RUNTIME_CACHE_TTL <= 5.0
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    section = workflow.split("integration-uhb:", 1)[1][:1500]
    for version in ("3.10", "3.11", "3.12", "3.13"):
        assert f'"{version}"' in section
