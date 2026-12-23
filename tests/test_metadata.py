from __future__ import annotations

import io
import shutil
import subprocess

import pytest
from PIL import Image

from tests.conftest import jpeg
from tests.test_layout import SHA, occ
from vkbackup.enrichers import JpegEnricher, VideoEnricher
from vkbackup.errors import EnrichError
from vkbackup.metadata import (
    CAMERA_NOTE,
    SENT_NOTE,
    build_xmp,
    capture_time,
    embed_xmp,
    jpeg_has_exif,
    jpeg_xmp,
    probe_tags,
    read_xmp,
)
from vkbackup.models import MediaMeta, StoredFile

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg"
)


def meta(ext="jpg", media="image/jpeg", capture=None, **kw) -> MediaMeta:
    first = occ(title="A <b>&\x02 / Чат", **kw)
    return MediaMeta(StoredFile(SHA, 1, ext, media, capture, "p"), first, (first, occ(6)))


def camera_exif() -> Image.Exif:
    exif = Image.Exif()
    exif[0x8769] = {0x9003: "2017:06:05 04:03:02", 0x9011: "+02:00"}
    return exif


def test_xmp_round_trip():
    fields = read_xmp(build_xmp(meta()))
    assert fields["ChatTitle"] == "A <b>& / Чат"
    assert fields["SenderName"] == "Ann/Bob" and fields["SentAt"] == "2019-03-04T05:06:07+03:00"
    assert fields["DateTimeOriginal"] == fields["SentAt"] and fields["DateSource"] == SENT_NOTE
    assert fields["SourceSha256"] == SHA and fields["ArchiveRef"] == "vk:5/10/0"
    assert fields["Occurrences"] == "vk:5/10/0; vk:6/10/0"
    assert "Occurrences" not in read_xmp(build_xmp(meta(), all_occurrences=False))


def test_camera_date_wins_and_is_labelled():
    fields = read_xmp(build_xmp(meta(capture="2017-06-05T04:03:02+02:00")))
    assert fields["DateTimeOriginal"] == "2017-06-05T04:03:02+02:00"
    assert fields["DateSource"] == CAMERA_NOTE and fields["SentAt"].startswith("2019")


def test_undated_messages_have_no_date_field():
    assert "DateTimeOriginal" not in read_xmp(build_xmp(meta(ts_iso=None)))


def test_jpeg_enricher(tmp_path):
    src, dst = tmp_path / "s.jpg", tmp_path / "d.jpg"
    src.write_bytes(jpeg())
    JpegEnricher().enrich(src, dst, meta())
    assert src.read_bytes() == jpeg()
    with Image.open(dst) as image:
        image.load()
        ifd = image.getexif().get_ifd(0x8769)
        assert (ifd[0x9003], ifd[0x9011]) == ("2019:03:04 05:06:07", "+03:00")
        with Image.open(src) as original:
            assert image.tobytes() == original.tobytes()


def test_jpeg_enricher_keeps_existing_metadata(tmp_path):
    src, dst = tmp_path / "s.jpg", tmp_path / "d.jpg"
    own = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'/>"
    src.write_bytes(embed_xmp(jpeg(exif=camera_exif()), own))
    JpegEnricher().enrich(src, dst, meta())
    assert dst.read_bytes() == src.read_bytes() and jpeg_xmp(dst.read_bytes()) == own


def test_jpeg_enricher_rejects_damage(tmp_path):
    (tmp_path / "s.jpg").write_bytes(b"\xff\xd8\x00garbage")
    with pytest.raises(EnrichError):
        JpegEnricher().enrich(tmp_path / "s.jpg", tmp_path / "d.jpg", meta())


def test_capture_time(tmp_path):
    (tmp_path / "a.jpg").write_bytes(jpeg(exif=camera_exif()))
    (tmp_path / "b.jpg").write_bytes(jpeg())
    assert (
        capture_time(tmp_path / "a.jpg", "jpg", "image/jpeg", "doc") == "2017-06-05T04:03:02+02:00"
    )
    assert capture_time(tmp_path / "b.jpg", "jpg", "image/jpeg", "photo") is None
    assert not jpeg_has_exif(jpeg())


@needs_ffmpeg
@pytest.mark.parametrize("ext", ["mp4", "mov", "mkv"])
def test_video_enricher(tmp_path, ext):
    src, dst = tmp_path / f"s.{ext}", tmp_path / f"d.{ext}"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=0.2:s=64x64", str(src)]
    subprocess.run(command, check=True)
    before = src.read_bytes()
    enricher = VideoEnricher()
    assert enricher.problem() is None and enricher.supports(meta(ext, "video/mp4"))
    enricher.enrich(src, dst, meta(ext, "video/mp4"))
    tags = probe_tags(dst)
    assert tags["creation_time"].startswith("2019-03-04T02:06:07")  # UTC
    assert "from Ann/Bob" in tags["comment"] and src.read_bytes() == before
    assert capture_time(dst, ext, "video/mp4", "doc") == "2019-03-04T02:06:07+00:00"
    assert capture_time(dst, ext, "video/mp4", "video") is None


@needs_ffmpeg
def test_video_enricher_reports_ffmpeg_errors(tmp_path):
    (tmp_path / "s.mp4").write_bytes(b"not a video")
    with pytest.raises(EnrichError, match="ffmpeg failed"):
        VideoEnricher().enrich(tmp_path / "s.mp4", tmp_path / "d.mp4", meta("mp4", "video/mp4"))


def test_missing_ffmpeg_is_reported(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    assert "install FFmpeg" in VideoEnricher().problem()


def test_thumbnail_sized_buffer_is_valid_jpeg():
    assert Image.open(io.BytesIO(jpeg())).format == "JPEG"
