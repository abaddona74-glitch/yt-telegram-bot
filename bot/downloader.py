"""yt-dlp ustidagi yupqa qatlam. Funksiyalar bloklaydi: asyncio.to_thread orqali chaqiring."""
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from yt_dlp import YoutubeDL

from . import cookies as jar

log = logging.getLogger("yt-dlp")
AUDIO = "audio"
QUALITIES = ("360", "480", "720", "1080")
_ID = re.compile(r"[\w-]{11}", re.ASCII)
_URL = re.compile(r"(?:https?://)?(?:[\w-]+\.)*(?:youtube\.com|youtu\.be)/\S+", re.I)


class UserError(Exception):
    """Matni foydalanuvchiga o'zicha ko'rsatiladigan xato."""


@dataclass
class Media:
    path: Path
    title: str
    author: str
    duration: int
    width: int | None
    height: int | None


def find_video_id(text: str) -> str | None:
    """Matndan video ID ni oladi. yt-dlp ga faqat shu ID beriladi, begona URL emas."""
    for match in _URL.finditer(text):
        raw = match.group()
        url = urlparse(raw if "://" in raw else f"https://{raw}")
        host = (url.hostname or "").lower()
        parts = [p for p in url.path.split("/") if p]
        vid = None
        if host == "youtu.be":
            vid = parts[0] if parts else None
        elif host == "youtube.com" or host.endswith(".youtube.com"):
            if parts[:1] == ["watch"]:
                vid = parse_qs(url.query).get("v", [None])[0]
            elif len(parts) > 1 and parts[0] in ("shorts", "live", "embed"):
                vid = parts[1]
        if vid and _ID.fullmatch(vid):
            return vid
    return None


def options(kind: str, folder: Path, max_mb: int, cookies: str | None, proxy: str | None = None) -> dict:
    opts = {
        "outtmpl": str(folder / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "logger": log,  # ogohlantirishlar asl sababni (403, 429...) ko'rsatadi
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 5,
        "concurrent_fragment_downloads": 4,
        "max_filesize": max_mb * 1024 * 1024,
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if cookies:
        opts["cookiefile"] = cookies
    if proxy:
        opts["proxy"] = proxy
    if kind == AUDIO:
        opts["format"] = "ba[ext=m4a]/ba/b"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}
        ]
    else:
        opts["format"] = "bv*+ba/b"
        # "res" qisqa tomonni oladi, shuning uchun vertikal Shorts ham to'g'ri tanlanadi.
        # H.264 + AAC Telegram ichida hamma telefonda ochiladi.
        opts["format_sort"] = [f"res:{kind}", "vcodec:h264", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
        opts["postprocessors"] = [
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}
        ]
        opts["postprocessor_args"] = {"merger": ["-movflags", "+faststart"]}
    return opts


def estimated_size(info: dict) -> int:
    formats = info.get("requested_formats") or [info]
    return sum(f.get("filesize") or f.get("filesize_approx") or 0 for f in formats)


def too_big(size: int, max_mb: int) -> UserError:
    return UserError(
        f"📦 Fayl ~{size / 1024 / 1024:.0f} MB, limit esa {max_mb} MB. "
        "Pastroq sifat yoki audioni tanlang."
    )


def download(
    video_id: str, kind: str, folder: Path, *, max_mb: int, max_duration: int,
    cookies: str | None, proxy: str | None = None,
) -> Media:
    limit = max_mb * 1024 * 1024
    if not cookies or not Path(cookies).is_file():  # akkaunt hali ulanmagan bo'lishi mumkin
        return _download(video_id, kind, folder, limit, max_mb, max_duration, None, proxy)
    # yt-dlp cookie faylini yopilganda qayta yozadi. Har yuklash o'z nusxasi bilan ishlaydi,
    # YouTube yangilagan cookie esa oxirida asosiy faylga qaytadi.
    before = Path(cookies).read_text("utf-8")
    used = folder / "cookies.txt"
    used.write_text(before, "utf-8")
    try:
        return _download(video_id, kind, folder, limit, max_mb, max_duration, str(used), proxy)
    finally:
        jar.keep_fresh(cookies, before, used)


def _download(
    video_id: str, kind: str, folder: Path, limit: int, max_mb: int, max_duration: int,
    cookies: str | None, proxy: str | None,
) -> Media:
    with YoutubeDL(options(kind, folder, max_mb, cookies, proxy)) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        if info.get("is_live") or info.get("live_status") == "is_upcoming":
            raise UserError("🔴 Jonli efir tugagach yuboring.")
        if (info.get("duration") or 0) > max_duration:
            raise UserError(f"⏱ Video juda uzun (limit {max_duration // 60} daqiqa).")
        # Hajmni yuklashdan OLDIN tekshiramiz: trafik va disk bekorga ketmaydi.
        size = estimated_size(info)
        if size > limit:
            raise too_big(size, max_mb)
        ydl.process_info(info)

    suffix = ".m4a" if kind == AUDIO else ".mp4"
    path = folder / f"{video_id}{suffix}"
    if not path.is_file():
        raise UserError(f"📦 Yuklab bo'lmadi: fayl {max_mb} MB dan katta bo'lishi mumkin.")
    if path.stat().st_size > limit:
        raise too_big(path.stat().st_size, max_mb)
    return Media(
        path=path,
        title=info.get("title") or video_id,
        author=info.get("uploader") or "",
        duration=int(info.get("duration") or 0),
        width=info.get("width"),
        height=info.get("height"),
    )
