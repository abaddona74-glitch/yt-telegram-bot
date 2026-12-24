import asyncio
import json
import logging
import os
import tempfile
import time
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.methods import GetMe
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiohttp import web
from yt_dlp.utils import DownloadError

from . import config, downloader as dl
from .retry import RetryConnect

log = logging.getLogger("bot")
HELP = "👋 YouTube havolasini yuboring, video yoki audiosini qaytaraman.\n🚫 Reklama yo'q, majburiy obuna yo'q."


class CompatSession(AiohttpSession):
    """Telegram'ga mos boshqa serverlar getMe da yangi maydonlarni bermasligi mumkin, aiogram esa ularsiz ishga tushmaydi."""

    def check_response(self, bot, method, status_code, content):
        if isinstance(method, GetMe):
            try:
                data = json.loads(content)
            except ValueError:
                data = None
            if isinstance(data, dict) and isinstance(data.get("result"), dict):
                for name, field in GetMe.__returning__.model_fields.items():
                    if field.is_required() and field.annotation is bool:
                        data["result"].setdefault(name, False)
                content = json.dumps(data)
        return super().check_response(bot, method, status_code, content)


def keyboard(video_id: str) -> InlineKeyboardMarkup:
    def button(text: str, kind: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=text, callback_data=f"dl:{kind}:{video_id}")

    video = [button(f"🎬 {q}p", q) for q in dl.QUALITIES]
    return InlineKeyboardMarkup(
        inline_keyboard=[video[:2], video[2:], [button("🎵 Audio", dl.AUDIO)]]
    )


def explain(error: DownloadError) -> str:
    text = str(error).lower()
    if "not a bot" in text or "429" in text or "player response" in text:
        return "🤖 YouTube bu serverga javob bermayapti (IP cheklangan bo'lishi mumkin)."
    if "private" in text or "unavailable" in text or "removed" in text:
        return "🔒 Video yopiq yoki o'chirilgan."
    if "confirm your age" in text:
        return "🔞 Video yosh cheklovi bilan himoyalangan."
    return "⚠️ Yuklab bo'lmadi. Birozdan keyin qayta urinib ko'ring."


def today() -> date:
    return datetime.now(timezone(timedelta(hours=5))).date()  # Toshkent vaqti


class DailyLimit:
    """Har kishining bugungi muvaffaqiyatli yuklashlari. Xotirada turadi: bot qayta yonsa, noldan boshlanadi."""

    def __init__(self, limit: int, unlimited: frozenset[int]) -> None:
        self.limit, self.unlimited = limit, unlimited
        self.day, self.used = today(), Counter()

    def reached(self, user: int) -> bool:
        if self.day != today():
            self.day, self.used = today(), Counter()
        return self.limit > 0 and user not in self.unlimited and self.used[user] >= self.limit

    def add(self, user: int) -> None:
        self.used[user] += 1


def build(cfg: config.Config) -> Dispatcher:
    dp = Dispatcher()
    slots = asyncio.Semaphore(cfg.workers)
    busy: set[int] = set()  # yuklayotgan va navbatda turganlar
    daily = DailyLimit(cfg.daily_limit, cfg.unlimited_users)
    cache: OrderedDict[str, tuple[str, float]] = OrderedDict()  # "kind:id" -> (file_id, oxirgi yuborilgan vaqti)

    if cfg.allowed_users:
        allowed = F.from_user.id.in_(cfg.allowed_users)
        dp.message.filter(allowed)
        dp.callback_query.filter(allowed)

    @dp.message(CommandStart())
    async def start(message: Message) -> None:
        await message.answer(HELP)

    @dp.message(F.text)
    async def link(message: Message) -> None:
        video_id = dl.find_video_id(message.text)
        if video_id:
            await message.reply("Formatni tanlang 👇", reply_markup=keyboard(video_id))
        elif message.chat.type == "private":
            await message.answer("🔗 Bu YouTube video havolasi emas.")

    async def send(message: Message, kind: str, file, media: dl.Media | None = None) -> Message:
        extra = {}
        if media:
            extra = {"duration": media.duration}
            if kind == dl.AUDIO:
                extra |= {"title": media.title, "performer": media.author}
            else:
                extra |= {"width": media.width, "height": media.height, "caption": media.title[:1000]}
        if kind == dl.AUDIO:
            return await message.answer_audio(file, **extra)
        return await message.answer_video(file, supports_streaming=True, **extra)

    @dp.callback_query(F.data.regexp(r"^dl:(audio|360|480|720|1080):[\w-]{11}$"))
    async def choose(query: CallbackQuery) -> None:
        message = query.message
        if not isinstance(message, Message):
            await query.answer("Xabar eskirgan, havolani qayta yuboring.")
            return
        _, kind, video_id = query.data.split(":")
        key, user = f"{kind}:{video_id}", query.from_user.id
        file_id, used_at = cache.get(key, ("", 0.0))
        if file_id and cfg.cache_hours and time.time() - used_at > cfg.cache_hours * 3600:
            del cache[key]  # server bu faylni tez orada o'chiradi
            file_id = ""
        if file_id:
            try:
                await send(message, kind, file_id)
            except TelegramBadRequest:
                cache.pop(key, None)  # fayl serverda qolmagan: qaytadan yuklaymiz
            else:
                await query.answer()
                cache[key] = (file_id, time.time())
                cache.move_to_end(key)
                return
        if user in busy:
            await query.answer("⏳ Avvalgi yuklash tugasin.", show_alert=True)
            return
        if daily.reached(user):
            await query.answer(
                f"📊 Bugungi limit tugadi ({cfg.daily_limit} ta). Ertaga yana urinib ko'ring.", show_alert=True
            )
            return
        if len(busy) >= cfg.workers + cfg.max_queue:
            await query.answer("🚦 Navbat to'la, birozdan keyin urinib ko'ring.", show_alert=True)
            return

        busy.add(user)
        try:
            await query.answer()
            status = await message.answer("⏳ Yuklanmoqda...")
            try:
                async with slots:
                    with tempfile.TemporaryDirectory(prefix="ytbot-") as tmp:
                        media = await asyncio.to_thread(
                            dl.download, video_id, kind, Path(tmp),
                            max_mb=cfg.max_mb, max_duration=cfg.max_duration,
                            cookies=cfg.cookies, proxy=cfg.proxy,
                        )
                        await status.edit_text("📤 Yuborilmoqda...")
                        name = f"{media.title[:80]}{media.path.suffix}".replace("/", "-")
                        sent = await send(message, kind, FSInputFile(media.path, filename=name), media)
            except dl.UserError as error:
                await status.edit_text(str(error))
            except DownloadError as error:
                log.warning("yt-dlp %s: %s", key, error)
                await status.edit_text(explain(error))
            except Exception:
                log.exception("Kutilmagan xato: %s", key)
                await status.edit_text("⚠️ Xatolik yuz berdi, qayta urinib ko'ring.")
            else:
                daily.add(user)
                file = sent.audio or sent.video
                if file:
                    cache[key] = (file.file_id, time.time())
                    if len(cache) > 1000:
                        cache.popitem(last=False)
                await status.delete()
        finally:
            busy.discard(user)

    return dp


async def serve_health(port: int) -> web.AppRunner:
    """Render kabi web-hostinglar ochiq port talab qiladi; uptime monitor ham shu yerga ping qiladi."""

    async def ok(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    server = web.Application()
    server.add_routes([web.get("/", ok), web.get("/healthz", ok)])
    runner = web.AppRunner(server, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    if cfg.api_url:
        session = CompatSession(timeout=1800, api=TelegramAPIServer.from_base(cfg.api_url))
    else:
        session = AiohttpSession(timeout=1800)
    session.middleware(RetryConnect())
    bot = Bot(cfg.token, session=session)
    port = os.getenv("PORT")
    runner = await serve_health(int(port)) if port else None
    try:
        await build(cfg).start_polling(bot, polling_timeout=30)
    finally:
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
