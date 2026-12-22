import asyncio
import json
from datetime import datetime

from aiohttp import ClientSession
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, GetMe, SendVideo
from aiogram.types import CallbackQuery, Chat, Message, Update, User, Video

from bot import __main__ as app, downloader as dl
from bot.config import Config

VID = "dQw4w9WgXcQ"


class FakeBot(Bot):
    def __init__(self):
        super().__init__("1:test")
        self.calls = []

    async def __call__(self, method, request_timeout=None):
        self.calls.append(method)
        if isinstance(method, (AnswerCallbackQuery, DeleteMessage)):
            return True
        video = None
        if isinstance(method, SendVideo):
            video = Video(file_id="FID", file_unique_id="u", width=1, height=1, duration=1)
        return message(video=video).as_(self)


def message(**kw):
    return Message(message_id=1, date=datetime.now(), chat=Chat(id=5, type="private"),
                   from_user=User(id=5, is_bot=False, first_name="M"), **kw)


def press(kind="720", user=5):
    return Update(update_id=1, callback_query=CallbackQuery(
        id="1", chat_instance="1", from_user=User(id=user, is_bot=False, first_name="M"),
        data=f"dl:{kind}:{VID}", message=message(text="x")))


def cfg(users=()):
    return Config("1:test", frozenset(users), None, 49, 3600, 1, None, None)


def names(bot):
    return [type(c).__name__ for c in bot.calls]


def test_download_then_cache(monkeypatch):
    seen = []

    def fake(video_id, kind, folder, **kw):
        seen.append(folder)
        path = folder / "a.mp4"
        path.write_bytes(b"x")
        return dl.Media(path, "T", "A", 1, 1, 1)

    monkeypatch.setattr(dl, "download", fake)

    async def run():
        bot, dp = FakeBot(), app.build(cfg())
        await dp.feed_update(bot, press())
        await dp.feed_update(bot, press())
        return bot

    bot = asyncio.run(run())
    assert names(bot).count("SendVideo") == 2 and len(seen) == 1
    assert bot.calls[-1].video == "FID"
    assert not seen[0].exists()


def test_error_is_shown_and_user_released(monkeypatch):
    def fake(*a, **kw):
        raise dl.UserError("katta")

    monkeypatch.setattr(dl, "download", fake)

    async def run():
        bot, dp = FakeBot(), app.build(cfg())
        await dp.feed_update(bot, press())
        await dp.feed_update(bot, press())
        return bot

    texts = [getattr(c, "text", None) for c in asyncio.run(run()).calls]
    assert texts.count("katta") == 2


def test_stranger_ignored():
    async def run():
        bot, dp = FakeBot(), app.build(cfg(users=[99]))
        await dp.feed_update(bot, press())
        await dp.feed_update(bot, Update(update_id=2, message=message(text="/start")))
        return bot

    assert asyncio.run(run()).calls == []


def test_link_shows_keyboard():
    async def run():
        bot, dp = FakeBot(), app.build(cfg())
        await dp.feed_update(bot, Update(update_id=1, message=message(text=f"https://youtu.be/{VID}")))
        return bot

    buttons = sum(asyncio.run(run()).calls[0].reply_markup.inline_keyboard, [])
    assert len(buttons) == 5 and all(len(b.callback_data) <= 64 for b in buttons)


def test_health():
    async def run():
        runner = await app.serve_health(0)
        port = runner.addresses[0][1]
        try:
            async with ClientSession() as http, http.get(f"http://127.0.0.1:{port}/healthz") as reply:
                return reply.status, await reply.text()
        finally:
            await runner.cleanup()

    assert asyncio.run(run()) == (200, "ok")


def test_get_me_without_new_fields():
    me = {"id": 11, "is_bot": True, "first_name": "Y", "can_join_groups": True}
    reply = app.CompatSession().check_response(Bot("1:test"), GetMe(), 200, json.dumps({"ok": True, "result": me}))
    assert reply.result.id == 11 and reply.result.is_bot and reply.result.can_join_groups
    assert reply.result.has_main_web_app is False


def test_blocked_server_message():
    error = app.DownloadError("ERROR: [youtube] x: Failed to extract any player response")
    assert "YouTube bu serverga" in app.explain(error)
