import asyncio
from dataclasses import replace

from bot import __main__ as app, cookies as jar, login
from test_bot import FakeBot, cfg
from test_cookies import ADMIN, GOOD, text_update


class FakeSession:
    url = "https://x.trycloudflare.com/T/"
    result: str | Exception = GOOD
    closed = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        FakeSession.closed += 1

    async def wait(self, cancelled):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def send_login(monkeypatch, tmp_path, user, result):
    monkeypatch.setattr(login, "available", lambda: True)
    monkeypatch.setattr(login, "Session", FakeSession)
    monkeypatch.setattr(FakeSession, "result", result)
    monkeypatch.setattr(FakeSession, "closed", 0)
    monkeypatch.setattr(jar, "check", lambda path, proxy=None: jar.UNKNOWN)

    async def run():
        bot = FakeBot()
        dp = app.build(replace(cfg(), cookies=str(tmp_path / "c.txt"), admin=ADMIN))
        for _ in range(2):  # ikkinchisi yuklash navbati bo'shaganini ham tekshiradi
            await dp.feed_update(bot, text_update(user, "/login"))
            await asyncio.sleep(0.2)
        return [getattr(c, "text", "") for c in bot.calls]

    return asyncio.run(run())


def test_login_saves_cookie(monkeypatch, tmp_path):
    texts = send_login(monkeypatch, tmp_path, ADMIN, GOOD)
    assert texts[-1] == app.LOGIN_DONE[jar.UNKNOWN] and FakeSession.closed == 2
    assert (tmp_path / "c.txt").read_text("utf-8") == GOOD


def test_login_error_is_shown(monkeypatch, tmp_path):
    texts = send_login(monkeypatch, tmp_path, ADMIN, login.LoginError("sabab"))
    assert texts.count("sabab") == 2 and FakeSession.closed == 2
    assert not (tmp_path / "c.txt").exists()


def test_stranger_cannot_login(monkeypatch, tmp_path):
    texts = send_login(monkeypatch, tmp_path, 6, GOOD)
    assert FakeSession.closed == 0 and not any("trycloudflare" in t for t in texts)


def test_page_needs_token(tmp_path, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer

    monkeypatch.setattr(login, "NOVNC", tmp_path)

    async def run():
        async with TestClient(TestServer(login.web_app("SIR", 1))) as client:
            return [(await client.get(p)).status for p in ("/", "/ws", "/novnc/", "/xato/", "/SIR/")]

    assert asyncio.run(run()) == [404, 404, 404, 404, 200]
