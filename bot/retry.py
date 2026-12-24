import asyncio
import logging

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramNetworkError
from aiohttp import ClientConnectorError

log = logging.getLogger("bot")


class RetryConnect(BaseRequestMiddleware):
    """Telegram'ga ulanib bo'lmasa, qayta urinadi. So'rov hali ketmagan, xabar ikki marta yuborilmaydi."""

    def __init__(self, delays=(0.5, 1, 2, 4, 8)):
        self.delays = delays

    async def __call__(self, make_request, bot, method):
        for delay in self.delays:
            try:
                return await make_request(bot, method)
            except TelegramNetworkError as error:
                if not isinstance(getattr(error, "original", None), ClientConnectorError):
                    raise
                log.warning("Telegram'ga ulanmadi (%s), qayta urinish: %ss", method.__api_method__, delay)
                await asyncio.sleep(delay)
        return await make_request(bot, method)
