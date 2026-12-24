import asyncio

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import GetMe
from aiohttp import ClientConnectorError, ServerDisconnectedError
from aiohttp.client_reqrep import ConnectionKey

from bot.retry import RetryConnect

KEY = ConnectionKey("api.telegram.org", 443, True, True, None, None, None)


def failing(original, times):
    """times marta xato beradi, keyin javob qaytaradi."""
    calls = []

    async def make_request(bot, method):
        calls.append(method)
        if len(calls) <= times:
            error = TelegramNetworkError(method=method, message="x")
            error.original = original
            raise error
        return "ok"

    return make_request, calls


def run(make_request):
    return asyncio.run(RetryConnect(delays=(0, 0))(make_request, None, GetMe()))


def test_retries_when_not_connected():
    make_request, calls = failing(ClientConnectorError(KEY, OSError(104, "reset")), 2)
    assert run(make_request) == "ok" and len(calls) == 3


def test_gives_up_after_last_delay():
    make_request, calls = failing(ClientConnectorError(KEY, OSError(104, "reset")), 9)
    with pytest.raises(TelegramNetworkError):
        run(make_request)
    assert len(calls) == 3


def test_no_retry_when_request_may_have_been_sent():
    make_request, calls = failing(ServerDisconnectedError(), 1)
    with pytest.raises(TelegramNetworkError):
        run(make_request)
    assert len(calls) == 1
