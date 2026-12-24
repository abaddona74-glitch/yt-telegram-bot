import asyncio
import io
import sqlite3
from dataclasses import replace
from datetime import datetime

import pytest
from aiogram.methods import SendMessage, SetMyCommands
from aiogram.types import Chat, Document, Message, Update, User

from bot import __main__ as app, cookies as jar, downloader as dl
from test_bot import VID, FakeBot, cfg, press

ADMIN = 5


def line(name, value="v", host=".youtube.com"):
    return f"{host}\tTRUE\t/\tTRUE\t1999999999\t{name}\t{value}\n"


GOOD = jar.HEADER + line("LOGIN_INFO") + line("SID")


def test_clean_keeps_only_youtube():
    text = (jar.HEADER + line("LOGIN_INFO", host="#HttpOnly_.youtube.com") + line("SID", host="www.youtube.com")
            + line("A", host=".google.com") + line("B", host=".notyoutube.com") + "axlat\n")
    out = jar.clean(text)
    assert out == jar.HEADER + line("LOGIN_INFO") + line("SID", host="www.youtube.com")
    assert jar.logged_in(out) and not jar.logged_in(jar.HEADER + line("SID", "LOGIN_INFO"))


@pytest.mark.parametrize("after,kept", [
    (jar.HEADER + line("LOGIN_INFO", "yangi"), True),
    (jar.HEADER + line("SID", "yangi"), False),  # YouTube sessiyani yopgan
])
def test_download_saves_rotated_cookie(monkeypatch, tmp_path, after, kept):
    store, folder = tmp_path / "cookies.txt", tmp_path / "dl"
    folder.mkdir()
    store.write_text(GOOD, "utf-8")

    def fake(video_id, kind, folder, limit, max_mb, max_duration, cookies, proxy):
        assert cookies != str(store)
        (folder / "cookies.txt").write_text(after, "utf-8")
        raise dl.UserError("xato bo'lsa ham saqlanadi")

    monkeypatch.setattr(dl, "_download", fake)
    with pytest.raises(dl.UserError):
        dl.download(VID, "audio", folder, max_mb=1, max_duration=1, cookies=str(store))
    assert store.read_text("utf-8") == (after if kept else GOOD)


def test_old_download_does_not_overwrite_newer_cookie(tmp_path):
    store, used = tmp_path / "c.txt", tmp_path / "used.txt"
    newer = jar.HEADER + line("LOGIN_INFO", "admin qo'ygan")
    store.write_text(newer, "utf-8")
    used.write_text(jar.HEADER + line("LOGIN_INFO", "kech qolgan"), "utf-8")
    jar.keep_fresh(str(store), GOOD, used)
    assert store.read_text("utf-8") == newer


def test_missing_cookie_file_is_fine(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(dl, "_download", lambda *a: seen.append(a[6]))
    dl.download(VID, "audio", tmp_path, max_mb=1, max_duration=1, cookies=str(tmp_path / "yo'q.txt"))
    assert seen == [None]


@pytest.mark.parametrize("state", [jar.OK, jar.DEAD, jar.UNKNOWN])
def test_replace_only_when_it_works(monkeypatch, tmp_path, state):
    store = tmp_path / "c.txt"
    store.write_text(GOOD, "utf-8")
    monkeypatch.setattr(jar, "check", lambda path, proxy=None: state)
    new = jar.HEADER + line("LOGIN_INFO", "yangi")
    assert jar.replace(str(store), new) == state
    assert store.read_text("utf-8") == (new if state == jar.OK else GOOD)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["c.txt"]


@pytest.mark.parametrize("warning,error,state", [
    (None, None, jar.OK),
    ("The provided YouTube account cookies are no longer valid.", None, jar.DEAD),
    (None, "Sign in to confirm you're not a bot", jar.DEAD),
    (None, "timed out", jar.UNKNOWN),
])
def test_check(monkeypatch, tmp_path, warning, error, state):
    class FakeYDL:
        def __init__(self, opts):
            self.log = opts["logger"]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, *_, **__):
            if warning:
                self.log.warning(warning)
            if error:
                raise app.DownloadError(error)

    monkeypatch.setattr(jar, "YoutubeDL", FakeYDL)
    store = tmp_path / "c.txt"
    store.write_text(GOOD, "utf-8")
    assert jar.check(str(store)) == state


@pytest.mark.parametrize("closed", [True, False])
def test_reads_firefox_profile(tmp_path, closed):
    db = sqlite3.connect(tmp_path / "cookies.sqlite")
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("CREATE TABLE moz_cookies (host, name, value, path, expiry, isSecure, originAttributes)")
    db.executemany("INSERT INTO moz_cookies VALUES (?, ?, 'v', '/', 1999999999000, 1, '')",
                   [(".youtube.com", "LOGIN_INFO"), (".google.com", "SID")])
    db.execute("PRAGMA user_version = 16")
    db.commit()
    if closed:
        db.close()
    text = jar.from_firefox(str(tmp_path))
    db.close()
    assert jar.logged_in(text) and "google" not in text


class AdminBot(FakeBot):
    async def download(self, *_, **__):
        return io.BytesIO(GOOD.encode())


def upload(user):
    return Update(update_id=1, message=Message(
        message_id=9, date=datetime.now(), chat=Chat(id=user, type="private"),
        from_user=User(id=user, is_bot=False, first_name="M"),
        document=Document(file_id="F", file_unique_id="u", file_name="cookies.txt", file_size=10)))


def test_only_admin_can_send_cookies(monkeypatch, tmp_path):
    got = []
    monkeypatch.setattr(jar, "replace", lambda path, text, proxy: got.append(text) or jar.OK)

    async def run(user):
        bot = AdminBot()
        dp = app.build(replace(cfg(), cookies=str(tmp_path / "c.txt"), admin=ADMIN))
        await dp.feed_update(bot, upload(user))
        return [type(c).__name__ for c in bot.calls]

    assert asyncio.run(run(6)) == [] and got == []
    assert asyncio.run(run(ADMIN)) == ["SendMessage", "DeleteMessage", "EditMessageText"] and got == [GOOD]


def test_admin_is_told_once_about_dead_cookie(monkeypatch, tmp_path):
    def blocked(*_, **__):
        raise app.DownloadError("Sign in to confirm you're not a bot")

    monkeypatch.setattr(dl, "download", blocked)

    async def run():
        bot = FakeBot()
        dp = app.build(replace(cfg(), cookies=str(tmp_path / "c.txt"), admin=99))
        await dp.feed_update(bot, press())
        await dp.feed_update(bot, press())
        return [c for c in bot.calls if isinstance(c, SendMessage) and c.chat_id == 99]

    assert len(asyncio.run(run())) == 1


def text_update(user, text):
    return Update(update_id=1, message=Message(
        message_id=9, date=datetime.now(), chat=Chat(id=user, type="private"),
        from_user=User(id=user, is_bot=False, first_name="M"), text=text))


def test_only_admin_sees_admin_commands(tmp_path):
    async def run(user):
        bot = FakeBot()
        dp = app.build(replace(cfg(), cookies=str(tmp_path / "c.txt"), admin=ADMIN))
        await dp.feed_update(bot, text_update(user, "/start"))
        return bot.calls

    stranger, admin = asyncio.run(run(6)), asyncio.run(run(ADMIN))
    assert "/cookies" not in stranger[0].text and "/cookies" in admin[0].text
    assert not any(isinstance(c, SetMyCommands) for c in stranger)
    for call in (c for c in admin if isinstance(c, SetMyCommands)):
        assert ("cookies" in [c.command for c in call.commands]) == (call.scope is not None)
        assert call.scope is None or call.scope.chat_id == ADMIN
