"""Le payload réellement envoyé au fournisseur contient les octets de l'image.

Vérifie JPEG et PNG, le MIME lu dans les octets, l'image corrompue (refus
contrôlé) et la limite de taille.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from uh import attachments, media
from uh.agent import _images_payload, _with_images
from uh.providers import request_messages

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


def make_image(path: Path, fmt: str = "PNG") -> Path:
    Image.new("RGB", (40, 30), (200, 40, 40)).save(path, format=fmt)
    return path


def test_a_jpeg_attachment_reaches_the_provider_as_image_content(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    session_id = "20261225-2000-bbbb"
    folder = attachments.session_dir(session_id)
    folder.mkdir(parents=True)
    original = make_image(folder / "photo.jpg", "JPEG")

    prepared = attachments.media_for([str(original)], session_id)
    sent = Path(prepared["images"][0])
    assert sent.is_file() and sent.read_bytes().startswith(b"\xff\xd8")

    outgoing = request_messages(
        _with_images([{"role": "user", "content": "que vois-tu ?"}], [str(sent)]),
        wire="openai",
        tools=[],
    )

    parts = outgoing[0]["content"]
    assert isinstance(parts, list) and parts[0]["type"] == "text"
    url = parts[1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    wire_bytes = base64.b64decode(url.split(",", 1)[1])
    assert wire_bytes == sent.read_bytes(), "le fournisseur reçoit les OCTETS de l'image"


def test_a_png_attachment_keeps_its_png_mime_and_bytes(tmp_path: Path) -> None:
    png = make_image(tmp_path / "shot.png", "PNG")
    payload = _images_payload([str(png)])
    assert len(payload) == 1

    outgoing = request_messages(
        _with_images([{"role": "user", "content": "décris"}], [str(png)]),
        wire="openai",
        tools=[],
    )

    url = outgoing[0]["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,"), (
        "le MIME vient des octets, pas d'un défaut jpeg"
    )
    assert base64.b64decode(url.split(",", 1)[1]) == png.read_bytes()


def test_a_corrupt_image_is_refused_with_a_controlled_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\n" + b"not really a png")

    with pytest.raises(media.MediaError):
        media.shrink_image(broken)


def test_an_oversized_upload_is_refused_before_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UH_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(attachments, "MAX_BYTES", 16)

    with pytest.raises(attachments.AttachmentError):
        attachments.save("20261225-2000-cccc", "big.png", b"x" * 64)
