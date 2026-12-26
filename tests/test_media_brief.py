"""Brief média vidéo : images clés horodatées, audio, transcription honnête.

Le modèle ne reçoit jamais la vidéo : il reçoit les images clés (pièces
multimodales) et un bloc texte mesuré. Sans piste audio ou sans moteur de
transcription, le bloc le DIT — aucune parole n'est inventée.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from uh import attachments, audio, media

_TUTOIEMENT = re.compile(
    r"\b(?:tu|ta|ton|tes|toi|te|distingue|pr[eé]tends|affirme|dis)\b", re.IGNORECASE
)


def video_record(**overrides: object) -> dict:
    record = {
        "kind": "video",
        "original": r"C:\tmp\clip.mp4",
        "seconds": 5.0,
        "codec": "h264",
        "audio": True,
        "frames": [{"path": "f1.jpg", "at": 0.62}, {"path": "f2.jpg", "at": 1.88}],
        "sent": ["f1.jpg", "f2.jpg"],
        "soundtrack": r"C:\tmp\clip-audio.wav",
    }
    record.update(overrides)
    return record


def test_a_silent_video_says_no_audio_and_never_transcribes(monkeypatch) -> None:
    called: list[Path] = []

    def boom(path, **_kwargs):
        called.append(Path(path))
        raise AssertionError("aucune transcription ne doit être tentée sans piste audio")

    monkeypatch.setattr(audio, "transcribe_timed", boom)
    record = video_record(audio=False, soundtrack="")

    brief = attachments.media_brief([record])

    assert "AUCUNE piste audio" in brief and "Ne pas inventer de paroles" in brief
    assert "audio=non" in brief
    assert called == []
    assert record["transcription"] == ""


def test_a_missing_engine_is_reported_and_no_transcript_is_invented(monkeypatch) -> None:
    def unavailable(path, **_kwargs):
        raise audio.AudioUnavailable("moteur local faster-whisper non installé")

    monkeypatch.setattr(audio, "transcribe_timed", unavailable)
    record = video_record(audio=True)

    brief = attachments.media_brief([record])

    assert "transcription indisponible" in brief and "faster-whisper" in brief
    assert "ne pas inventer de paroles" in brief
    assert record["transcription"] == ""


def test_a_with_audio_video_carries_a_timestamped_transcript(monkeypatch, tmp_path: Path) -> None:
    wav = tmp_path / "clip-audio.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 40)
    monkeypatch.setattr(
        audio,
        "transcribe_timed",
        lambda path, **_kwargs: {
            "text": "Bonjour à tous",
            "engine": "whisper-local",
            "segments": [
                {"start": 0.0, "end": 1.25, "text": "Bonjour"},
                {"start": 1.25, "end": 2.5, "text": "à tous"},
            ],
        },
    )
    record = video_record(audio=True, soundtrack=str(wav))

    brief = attachments.media_brief([record])

    assert "Transcription audio locale (whisper-local) horodatée" in brief
    assert "[0.00s → 1.25s] Bonjour" in brief
    assert "[1.25s → 2.50s] à tous" in brief
    assert "0.62s" in brief and "1.88s" in brief, "les instants des images clés sont nommés"
    assert "texte réellement lisible" in brief and "paroles transcrites" in brief
    assert record["transcription"] == "Bonjour à tous"


def test_a_video_prepare_exposes_frame_times_and_audio_flag(tmp_path: Path) -> None:
    if not media.ffmpeg_path():
        pytest.skip("ffmpeg absent")
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        [
            media.ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=10:duration=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(clip),
        ],
        capture_output=True,
        check=False,
        timeout=120,
    )
    if not clip.is_file():
        pytest.skip("ffmpeg ne peut pas encoder libx264 ici")

    record = media.prepare(clip)

    assert record["kind"] == "video"
    assert record["frames"], "les images clés portent leur instant"
    assert all(isinstance(frame.get("at"), float) for frame in record["frames"])
    assert record["frame_times"] == media.frame_times(float(record["seconds"]))
    assert record["audio"] is False and record["soundtrack"] == ""


def test_an_inaccessible_video_is_reported_without_crashing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    session_id = "20261225-2000-aaaa"
    folder = attachments.session_dir(session_id)
    folder.mkdir(parents=True)
    clip = folder / "ghost.mp4"
    clip.write_bytes(b"not a real video")

    prepared = attachments.media_for([str(clip)], session_id)

    item = prepared["items"][0]
    assert "error" in item and item["error"], "un fichier vidéo illisible est un refus lisible"
    assert prepared["images"] == []
    brief = attachments.media_brief(prepared["items"])
    assert "média non préparé" in brief


def test_an_image_record_is_described_for_vision() -> None:
    record = {
        "kind": "image",
        "original": r"C:\tmp\shot.png",
        "width": 800,
        "height": 600,
        "bytes": 1234,
    }
    brief = attachments.media_brief([record])
    assert "IMAGE shot.png" in brief and "800x600" in brief
    assert "modèle vision" in brief


@pytest.mark.parametrize(
    "original",
    [r"C:\tmp\shot.png", "/tmp/shot.png", "media/shot.png", "shot.png"],
)
def test_an_image_name_is_extracted_the_same_way_on_every_os(original: str) -> None:
    record = {
        "kind": "image",
        "original": original,
        "width": 800,
        "height": 600,
        "bytes": 1234,
    }

    brief = attachments.media_brief([record])

    assert "IMAGE shot.png : 800x600, 1234 octets" in brief
    assert record["original"] == original, "le chemin d'origine reste intact"


def test_failed_frame_extraction_keeps_timestamps_aligned(tmp_path: Path, monkeypatch) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    expected = media.frame_times(3.0, count=3)
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        target = Path(cmd[-1])
        if len(calls) == 1:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        target.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(media, "VIDEO_FRAMES", 3)
    monkeypatch.setattr(media, "ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(
        media,
        "video_info",
        lambda path: {"seconds": 3.0, "codec": "h264", "audio": False, "hevc": False},
    )
    monkeypatch.setattr(media, "video_audio", lambda path: None)
    monkeypatch.setattr(media.subprocess, "run", fake_run)

    record = media.prepare(clip)

    frames = record["frames"]
    assert [frame["at"] for frame in frames] == expected[1:]
    assert [Path(frame["path"]).name for frame in frames] == [
        "clip-frame2.jpg",
        "clip-frame3.jpg",
    ]
    assert record["frame_times"] == expected[1:]


def test_the_injected_transcript_is_capped_and_the_cut_is_announced(monkeypatch) -> None:
    many = [
        {
            "start": float(index),
            "end": float(index) + 0.9,
            "text": "parole-" + ("x" * 300) + f"-{index}",
        }
        for index in range(40)
    ]
    monkeypatch.setattr(
        audio,
        "transcribe_timed",
        lambda path, **_kwargs: {
            "text": " ".join(segment["text"] for segment in many),
            "engine": "whisper-local",
            "segments": many,
        },
    )
    record = video_record()

    brief = attachments.media_brief([record])

    assert attachments.BRIEF_TRANSCRIPT_MAX_CHARS == 4000
    assert "transcription coupée" in brief
    assert f"plafond {attachments.BRIEF_TRANSCRIPT_MAX_CHARS} caractères" in brief
    assert "parole-" in brief
    assert "parole-" + ("x" * 300) + "-39" not in brief, "les segments au-delà du plafond sont omis"
    assert record["transcription"].endswith("[… coupée]")
    assert len(record["transcription"]) <= attachments.BRIEF_TRANSCRIPT_MAX_CHARS + 20
    # Le brief lui-même reste borné : le plafond n'est pas qu'un commentaire.
    assert len(brief) < attachments.BRIEF_TRANSCRIPT_MAX_CHARS + 1200


def test_a_long_audio_is_transcribed_only_up_to_the_processing_cap(
    monkeypatch, tmp_path: Path
) -> None:
    wav = tmp_path / "long.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 40)
    seen: list[object] = []
    monkeypatch.setattr(audio.local, "whisper_available", lambda: True)
    monkeypatch.setattr(audio, "seconds_of", lambda path: 900.0)

    def fake_segments(path, *, language="fr", max_seconds=None):
        seen.append(max_seconds)
        return [{"start": 0.0, "end": 1.0, "text": "début"}]

    monkeypatch.setattr(audio.local, "whisper_segments", fake_segments)

    result = audio.transcribe_timed(wav, max_seconds=attachments.BRIEF_MAX_AUDIO_SECONDS)

    assert attachments.BRIEF_MAX_AUDIO_SECONDS == 300.0
    assert seen == [300.0], "le moteur ne traite que les 300 premières secondes"
    assert result["seconds"] == 900.0
    assert result["processed_seconds"] == 300.0
    assert result["truncated_seconds"] is True


def test_the_brief_passes_the_duration_cap_and_announces_it(monkeypatch) -> None:
    seen: dict = {}

    def fake_transcribe(path, **kwargs):
        seen.update(kwargs)
        return {
            "text": "Bonjour",
            "engine": "whisper-local",
            "segments": [{"start": 0.0, "end": 1.0, "text": "Bonjour"}],
            "seconds": 900.0,
            "processed_seconds": 300.0,
            "truncated_seconds": True,
        }

    monkeypatch.setattr(audio, "transcribe_timed", fake_transcribe)
    record = video_record(seconds=900.0)

    brief = attachments.media_brief([record])

    assert seen.get("max_seconds") == attachments.BRIEF_MAX_AUDIO_SECONDS
    assert "audio traité : 300.0s sur 900.0s" in brief
    assert "le reste n'a pas été transcrit" in brief


def test_whisper_segments_sends_clip_timestamps_for_a_capped_duration(
    monkeypatch, tmp_path: Path
) -> None:
    import sys as _sys
    import types

    captured: dict = {}

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            captured.update(kwargs)
            segment = types.SimpleNamespace(start=0.0, end=1.0, text="ok")
            return [segment], None

    fake_module = types.SimpleNamespace(WhisperModel=lambda *a, **k: FakeModel())
    monkeypatch.setitem(_sys.modules, "faster_whisper", fake_module)
    monkeypatch.setattr(audio.local, "whisper_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(audio.local, "_MODEL", FakeModel())
    monkeypatch.setattr(audio.local, "_MODEL_KEY", ("cpu", "int8"))
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"RIFF" + b"\x00" * 20)

    segments = audio.local.whisper_segments(
        clip, language="fr", max_seconds=attachments.BRIEF_MAX_AUDIO_SECONDS
    )

    assert segments == [{"start": 0.0, "end": 1.0, "text": "ok"}]
    assert captured.get("clip_timestamps") == [0.0, 300.0]
    assert captured.get("vad_filter") is True
    assert captured.get("language") == "fr"


def test_the_media_brief_never_addresses_the_model_informally(monkeypatch) -> None:
    monkeypatch.setattr(
        audio,
        "transcribe_timed",
        lambda path, **_kwargs: {
            "text": "Bonjour",
            "engine": "whisper-local",
            "segments": [{"start": 0.0, "end": 1.0, "text": "Bonjour"}],
        },
    )
    record = video_record()

    brief = attachments.media_brief([record])

    assert "La réponse doit distinguer" in brief
    assert _TUTOIEMENT.search(brief) is None, "le brief ne tutoie jamais le modèle"


def test_an_unknown_audio_duration_never_announces_a_cut(monkeypatch, tmp_path: Path) -> None:
    wav = tmp_path / "unknown.wav"
    wav.write_bytes(b"RIFF" + b"\x00" * 40)
    monkeypatch.setattr(audio.local, "whisper_available", lambda: True)
    monkeypatch.setattr(audio, "seconds_of", lambda path: 0.0)
    seen: list[object] = []

    def fake_segments(path, *, language="fr", max_seconds=None):
        seen.append(max_seconds)
        return [{"start": 0.0, "end": 1.0, "text": "début"}]

    monkeypatch.setattr(audio.local, "whisper_segments", fake_segments)

    result = audio.transcribe_timed(wav, max_seconds=attachments.BRIEF_MAX_AUDIO_SECONDS)

    assert result["seconds"] == 0.0
    assert result["processed_seconds"] == 0.0
    assert result["truncated_seconds"] is False, "durée inconnue : aucune coupure annoncée"
    assert seen == [300.0]
    monkeypatch.setattr(audio, "transcribe_timed", lambda path, **kwargs: result)
    brief = attachments.media_brief([video_record()])
    assert "audio traité" not in brief
    assert "le reste n'a pas été transcrit" not in brief
