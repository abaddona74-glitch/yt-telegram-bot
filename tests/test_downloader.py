import pytest
from yt_dlp import YoutubeDL

from bot import downloader as dl

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("text", [
    f"https://www.youtube.com/watch?v={VID}&list=abc",
    f"qara https://youtu.be/{VID}?si=x zo'r",
    f"youtube.com/shorts/{VID}",
    f"https://music.youtube.com/watch?v={VID}",
    f"https://m.youtube.com/live/{VID}",
])
def test_finds_id(text):
    assert dl.find_video_id(text) == VID


@pytest.mark.parametrize("text", [
    "salom",
    "https://youtube.com/@channel",
    f"https://youtube.com.evil.com/watch?v={VID}",
    f"https://evil.com/watch?v={VID}",
    "https://youtu.be/short",
])
def test_rejects(text):
    assert dl.find_video_id(text) is None


def fmt(i, w=None, h=None, v="none", a="none", ext="mp4"):
    return {"format_id": i, "url": "http://x/" + i, "ext": ext, "width": w, "height": h,
            "vcodec": v, "acodec": a, "protocol": "https", "filesize": 1000}


def pick(kind, formats, tmp_path):
    with YoutubeDL(dl.options(kind, tmp_path, 49, None)) as ydl:
        return ydl.process_ie_result(
            {"id": VID, "title": "t", "extractor": "x", "extractor_key": "X", "formats": formats},
            download=False)


AUDIO = [fmt("opus", a="opus", ext="webm"), fmt("aac", a="mp4a.40.2", ext="m4a")]


@pytest.mark.parametrize("kind,expected", [("360", "360"), ("720", "720"), ("1080", "1080")])
@pytest.mark.parametrize("vertical", [False, True])
def test_quality(kind, expected, vertical, tmp_path):
    video = []
    for w, h in ((640, 360), (1280, 720), (1920, 1080), (3840, 2160)):
        size = (h, w) if vertical else (w, h)
        video += [fmt(f"{h}", *size, v="avc1.64"), fmt(f"{h}vp9", *size, v="vp9", ext="webm")]
    info = pick(kind, AUDIO + video, tmp_path)
    assert info["format_id"] == f"{expected}+aac"
    assert dl.estimated_size(info) == 2000


def test_audio(tmp_path):
    assert pick("audio", AUDIO, tmp_path)["format_id"] == "aac"
