"""YouTube cookie'lari: saqlash, tekshirish va Firefox profilidan olish. Funksiyalar bloklaydi."""
import contextlib
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.utils import YoutubeDLError

log = logging.getLogger("bot")
HEADER = "# Netscape HTTP Cookie File\n"
OK, DEAD, UNKNOWN = "ok", "dead", "unknown"
TEST_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
_lock = threading.Lock()


def clean(text: str) -> str:
    """Faqat YouTube qatorlarini qoldiradi: boshqa saytlarning cookie'lari serverda turmasin."""
    lines = []
    for line in text.splitlines():
        fields = line.removeprefix("#HttpOnly_").split("\t")
        if len(fields) == 7 and f".{fields[0].lstrip('.')}".endswith(".youtube.com"):
            lines.append("\t".join(fields))
    return HEADER + "".join(f"{line}\n" for line in lines)


def logged_in(text: str) -> bool:
    """YouTube sessiyani yopsa, LOGIN_INFO ni o'chiradi."""
    return any(line.split("\t")[5:6] == ["LOGIN_INFO"] for line in text.splitlines())


def save(path: str, text: str, only_if: str | None = None) -> bool:
    """Faylni bir zumda almashtiradi. only_if berilsa, fayl shu orada o'zgarmagan bo'lsagina yozadi."""
    target = Path(path)
    with _lock:
        if only_if is not None and (not target.is_file() or target.read_text("utf-8") != only_if):
            return False
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".cookies-")  # huquqi 600
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(text)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    return True


def keep_fresh(path: str, before: str, used: Path) -> None:
    """YouTube yuklash paytida cookie'ni yangilagan bo'lsa, yangisini saqlaydi."""
    try:
        after = clean(used.read_text("utf-8"))
        if logged_in(after) and after != before:
            save(path, after, only_if=before)
    except OSError as error:
        log.debug("Cookie saqlanmadi: %s", error)  # masalan, fayl faqat o'qishga ulangan


def is_dead(text: str) -> bool:
    text = text.lower()
    return "cookies are no longer valid" in text or "not a bot" in text


class _Log:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def debug(self, _: str) -> None:
        pass

    def warning(self, text: str) -> None:
        self.lines.append(text)

    error = warning


def check(path: str, proxy: str | None = None) -> str:
    """Bitta videoning ma'lumotini so'rab ko'radi (yuklamaydi) va yo'l-yo'lakay cookie'ni yangilaydi."""
    file = Path(path)
    if not file.is_file():
        return DEAD
    before = file.read_text("utf-8")
    if not logged_in(before):
        return DEAD
    logger = _Log()
    with tempfile.TemporaryDirectory(prefix="ytbot-") as tmp:
        used = Path(tmp) / "cookies.txt"
        used.write_text(before, "utf-8")
        opts = {
            "cookiefile": str(used), "logger": logger, "quiet": True, "noprogress": True,
            "socket_timeout": 30, "js_runtimes": {"deno": {}, "node": {}},
        }
        if proxy:
            opts["proxy"] = proxy
        try:
            with YoutubeDL(opts) as ydl:
                ydl.extract_info(TEST_VIDEO, download=False)
            failed = False
        except YoutubeDLError as error:
            logger.lines.append(str(error))
            failed = True
        keep_fresh(path, before, used)
    if is_dead("\n".join(logger.lines)):
        return DEAD
    return UNKNOWN if failed else OK


def replace(path: str, text: str, proxy: str | None = None) -> str:
    """Yangi cookie'ni avval tekshiradi, ishlasagina eskisining o'rniga qo'yadi."""
    text = clean(text)
    if not logged_in(text):
        return DEAD
    with tempfile.TemporaryDirectory(prefix="ytbot-") as tmp:
        candidate = Path(tmp) / "new.txt"
        candidate.write_text(text, "utf-8")
        state = check(str(candidate), proxy)
        if state == OK:
            save(path, candidate.read_text("utf-8"))  # tekshiruvda yangilangan bo'lishi mumkin
    return state


def from_firefox(profile: str) -> str:
    """Firefox profilidagi YouTube cookie'lari, cookies.txt ko'rinishida."""
    from yt_dlp.cookies import extract_cookies_from_browser

    with tempfile.TemporaryDirectory(prefix="ytbot-") as tmp:
        # Firefox keskin yopilsa, oxirgi cookie'lar -wal faylida qoladi, yt-dlp esa uni o'qimaydi
        for name in ("cookies.sqlite", "cookies.sqlite-wal"):
            source = Path(profile) / name
            if source.is_file():
                shutil.copyfile(source, Path(tmp) / name)
        if (Path(tmp) / "cookies.sqlite").is_file():
            with contextlib.closing(sqlite3.connect(Path(tmp) / "cookies.sqlite")) as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        jar = extract_cookies_from_browser("firefox", tmp)
        file = Path(tmp) / "all.txt"
        jar.save(str(file), ignore_discard=True, ignore_expires=True)
        return clean(file.read_text("utf-8"))


def main() -> int:
    """./login shu yerga keladi: python -m bot.cookies <firefox profili>"""
    target = os.environ["COOKIES_FILE"]
    try:
        text = from_firefox(sys.argv[1])
    except FileNotFoundError:
        text = ""
    if not logged_in(text):
        print("❌ YouTube'ga kirilmagan. ./login ni qayta ishga tushiring.")
        return 1
    state = replace(target, text, os.getenv("PROXY_URL", "").strip() or None)
    if state == OK:
        print("✅ Akkaunt ulandi, cookie ishlayapti.")
        return 0
    if state == DEAD:
        print("❌ YouTube bu sessiyani qabul qilmadi. Eski cookie joyida qoldi.")
    else:
        print("⚠️ Tekshirib bo'lmadi (tarmoq yoki YouTube xatosi). Birozdan keyin qayta urining.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
