"""The audio availability probe must not load native runtimes.

These tests are behavioural: they use fresh Python processes to prove that
``faster_whisper``/``ctranslate2`` stay out of ``sys.modules`` until an actual
transcription asks for them.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from uh import audio
from uh.audio import local as audio_local

ROOT = Path(__file__).resolve().parents[1]


def fresh(code: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["UH_HOME"] = str(tmp_path / "uh_home")
    env["HOME"] = str(tmp_path / "uh_home")
    env["USERPROFILE"] = str(tmp_path / "uh_home")
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def test_importing_audio_package_does_not_load_faster_whisper(tmp_path: Path) -> None:
    result = fresh(
        "import sys, uh.audio\n"
        "print('faster_whisper', 'faster_whisper' in sys.modules)\n"
        "print('ctranslate2', 'ctranslate2' in sys.modules)\n",
        tmp_path,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert "faster_whisper False" in result.stdout
    assert "ctranslate2 False" in result.stdout


def test_whisper_available_reports_presence_without_importing(tmp_path: Path) -> None:
    result = fresh(
        "import importlib.util, sys\n"
        "from uh.audio.local import whisper_available\n"
        "expected = importlib.util.find_spec('faster_whisper') is not None\n"
        "got = whisper_available()\n"
        "print('match', isinstance(got, bool) and got is expected)\n"
        "print('faster_whisper', 'faster_whisper' in sys.modules)\n"
        "print('ctranslate2', 'ctranslate2' in sys.modules)\n",
        tmp_path,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert "match True" in result.stdout
    assert "faster_whisper False" in result.stdout
    assert "ctranslate2 False" in result.stdout


def test_whisper_available_does_not_load_ctranslate2(tmp_path: Path) -> None:
    result = fresh(
        "import sys\n"
        "from uh.audio.local import whisper_available\n"
        "whisper_available()\n"
        "print('ctranslate2', 'ctranslate2' in sys.modules)\n",
        tmp_path,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert "ctranslate2 False" in result.stdout


def test_capabilities_does_not_load_native_runtime(tmp_path: Path) -> None:
    result = fresh(
        "import sys\n"
        "from uh import audio\n"
        "from uh.audio import local\n"
        "local.free_vram_gb = lambda: None\n"
        "local.xtts_python = lambda: None\n"
        "local.piper = lambda: None\n"
        "data = audio.capabilities()\n"
        "print('has_whisper', any(e['name'] == 'whisper' for e in data['engines']))\n"
        "print('faster_whisper', 'faster_whisper' in sys.modules)\n"
        "print('ctranslate2', 'ctranslate2' in sys.modules)\n",
        tmp_path,
    )
    assert result.returncode == 0, result.stderr[-800:]
    assert "has_whisper True" in result.stdout
    assert "faster_whisper False" in result.stdout
    assert "ctranslate2 False" in result.stdout


def test_whisper_available_missing_spec_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(audio_local.importlib.util, "find_spec", lambda name: None)
    assert audio_local.whisper_available() is False


@pytest.mark.parametrize(
    "error",
    [
        ModuleNotFoundError("faster_whisper"),
        ValueError("broken spec"),
        RuntimeError("probe failure"),
    ],
)
def test_whisper_available_resolution_error_returns_false(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def broken(name: str):
        raise error

    monkeypatch.setattr(audio_local.importlib.util, "find_spec", broken)
    assert audio_local.whisper_available() is False


def test_whisper_segments_loads_faster_whisper_only_when_called(tmp_path: Path) -> None:
    result = fresh(
        "import builtins, sys, types\n"
        "from pathlib import Path\n"
        "from uh.audio import local\n"
        "before = 'faster_whisper' in sys.modules\n"
        "calls = []\n"
        "real_import = builtins.__import__\n"
        "def fake_import(name, *args, **kwargs):\n"
        "    if name == 'faster_whisper':\n"
        "        calls.append(name)\n"
        "        fake = types.ModuleType('faster_whisper')\n"
        "        class FakeModel:\n"
        "            def __init__(self, *a, **k): pass\n"
        "            def transcribe(self, audio, **kwargs):\n"
        "                seg = types.SimpleNamespace(start=0.0, end=1.0, text='ok')\n"
        "                return [seg], None\n"
        "        fake.WhisperModel = FakeModel\n"
        "        sys.modules['faster_whisper'] = fake\n"
        "        return fake\n"
        "    return real_import(name, *args, **kwargs)\n"
        "builtins.__import__ = fake_import\n"
        "local.whisper_device = lambda: ('cpu', 'int8')\n"
        "segments = local.whisper_segments(Path('dummy.wav'))\n"
        "print('before', before)\n"
        "print('import_calls', len(calls))\n"
        "print('segments', segments)\n",
        tmp_path,
    )
    assert result.returncode == 0, result.stderr[-1000:]
    assert "before False" in result.stdout
    assert "import_calls 1" in result.stdout
    assert "segments [{'start': 0.0, 'end': 1.0, 'text': 'ok'}]" in result.stdout


def test_transcribe_whisper_path_works_with_simulated_engine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip = tmp_path / "clip.wav"
    monkeypatch.setattr(audio, "mistral_key", lambda: "")
    monkeypatch.setattr(audio, "save_clip", lambda session_id, data, suffix=".wav": clip)
    monkeypatch.setattr(audio_local, "whisper_available", lambda: True)
    monkeypatch.setattr(audio_local, "whisper_transcribe", lambda path, language="fr": "bonjour")

    result = audio.transcribe(b"RIFF-fake", session_id="native-import-test")

    assert result == {"text": "bonjour", "engine": "whisper", "clip": str(clip)}
