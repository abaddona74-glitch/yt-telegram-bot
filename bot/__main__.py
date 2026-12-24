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
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.methods import GetMe
from aiogram.types import (
    BotCommand, BotCommandScopeChat, CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)
from aiohttp import web
from yt_dlp.utils import DownloadError

from . import config, cookies as jar, downloader as dl, login
from .retry import RetryConnect

log = logging.getLogger("bot")
HELP = "👋 YouTube havolasini yuboring, video yoki audiosini qaytaraman.\n🚫 Reklama yo'q, majburiy obuna yo'q."

COMMANDS = [BotCommand(command="start", description="Botdan qanday foydalanish")]
ADMIN_COMMANDS = [
    BotCommand(command="login", description="🔑 YouTube akkauntini ulash"),
    BotCommand(command="cookies", description="🍪 YouTube akkaunti holati"),
]
ADMIN_HELP = (
    "\n\n🔧 Admin:\n/login - YouTube akkauntini ulash\n/cookies - YouTube akkaunti ishlayaptimi\n"
    "cookies.txt faylini yuborsangiz, tekshirib o'rnataman"
)
COOKIE_DEAD = (
    "🍪 YouTube akkaunti ulanmagan yoki cookie eskirgan, yuklash ishlamasligi mumkin.\n\n"
    "/login ni bosib, akkauntga kiring yoki yangi cookies.txt faylini shu yerga yuboring."
)
COOKIE_STATES = {
    jar.OK: "✅ Cookie ishlayapti.",
    jar.DEAD: COOKIE_DEAD,
    jar.UNKNOWN: "⚠️ Tekshirib bo'lmadi (tarmoq yoki YouTube xatosi). Keyinroq urinib ko'ring.",
}
LOGIN_OPEN = (
    "🔑 Havola tayyor. Kirganingizda yoki 30 daqiqadan keyin o'zi yopiladi.\n\n"
    "Unda serverdagi brauzer ochiladi. YouTube'ga ALOHIDA akkaunt bilan kiring, asosiysi bilan emas. "
    "Kirganingizdan keyin qolganini o'zim qilaman.\n\n"
    "Havolani hech kimga bermang."
)
LOGIN_DONE = {
    jar.OK: "✅ Akkaunt ulandi va ishlayapti.",
    jar.DEAD: "❌ Kirdingiz, lekin YouTube bu sessiyani serverda qabul qilmadi. Birozdan keyin qayta urining.",
    jar.UNKNOWN: "⚠️ Akkaunt ulandi, lekin tekshirib bo'lmadi. Video yuborib ko'ring yoki keyinroq /cookies ni bosing.",
}
COOKIE_REPLACED = {
    jar.OK: "✅ Yangi cookie qo'yildi va ishlayapti.",
    jar.DEAD: "❌ Bu cookie ishlamaydi (YouTube'ga kirilmagan yoki eskirgan). Eskisi joyida qoldi.",
    jar.UNKNOWN: "⚠️ Tekshirib bo'lmadi, eskisi joyida qoldi. Keyinroq qayta yuboring.",
}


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


class CookieWatch:
    """Cookie o'lsa, adminga bir marta yozadi. Tuzalgach, yana kuzatadi."""

    def __init__(self, cfg: config.Config, slots: asyncio.Semaphore) -> None:
        self.cfg, self.slots, self.alerted = cfg, slots, False
        self.cancelled: asyncio.Event | None = None  # /login ketayotgan bo'lsa

    async def dead(self, bot: Bot) -> None:
        if self.alerted or not self.cfg.admin:
            return
        self.alerted = True
        try:
            await bot.send_message(self.cfg.admin, COOKIE_DEAD)
        except TelegramAPIError as error:  # masalan, admin botga /start bosmagan
            self.alerted = False
            log.warning("Adminga yozib bo'lmadi: %s", error)

    async def check(self, bot: Bot) -> str:
        async with self.slots:  # yuklash bilan bir vaqtda ishlab, xotirani to'ldirmasin
            state = await asyncio.to_thread(jar.check, self.cfg.cookies, self.cfg.proxy)
        log.info("Cookie holati: %s", state)
        if state == jar.OK:
            self.alerted = False
        elif state == jar.DEAD:
            await self.dead(bot)
        return state

    async def replace(self, text: str) -> str:
        async with self.slots:
            state = await asyncio.to_thread(jar.replace, self.cfg.cookies, text, self.cfg.proxy)
        if state == jar.OK:
            self.alerted = False
        return state

    async def login(self, status: Message) -> None:
        """Yuklashlar to'xtab turadi: kuchsiz serverda brauzer bilan birga xotiraga sig'maydi."""
        taken = 0
        try:
            for _ in range(self.cfg.workers):
                await self.slots.acquire()
                taken += 1
            async with login.Session() as session:
                await status.edit_text(LOGIN_OPEN, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🌐 YouTube'ga kirish", url=session.url)],
                    [InlineKeyboardButton(text="✖️ Bekor qilish", callback_data="login:cancel")],
                ]))
                text = await session.wait(self.cancelled)
            await status.edit_text("⏳ Kirdingiz. Tekshiryapman...")
            state = await asyncio.to_thread(jar.replace, self.cfg.cookies, text, self.cfg.proxy, True)
            self.alerted = state == jar.DEAD
            await status.edit_text(LOGIN_DONE[state])
        except login.LoginError as error:
            await status.edit_text(str(error))
        except Exception:
            log.exception("/login xatosi")
            await status.edit_text("⚠️ Xatolik yuz berdi, qayta urinib ko'ring.")
        finally:
            self.cancelled = None
            for _ in range(taken):
                self.slots.release()

    async def run(self, bot: Bot) -> None:
        while True:
            try:
                await self.check(bot)
            except Exception:
                log.exception("Cookie tekshiruvida xato")
            await asyncio.sleep(self.cfg.check_hours * 3600)


async def show_commands(bot: Bot, admin: int) -> None:
    """Telegramdagi "/" ro'yxati. Admin buyruqlari faqat admin bilan chatda ko'rinadi."""
    try:
        await bot.set_my_commands(COMMANDS)
        if admin:
            await bot.set_my_commands(COMMANDS + ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=admin))
    except TelegramAPIError as error:  # admin botga hali /start bosmagan bo'lishi mumkin
        log.warning("Buyruqlar ro'yxati o'rnatilmadi: %s", error)


def build(cfg: config.Config) -> Dispatcher:
    dp = Dispatcher()
    slots = asyncio.Semaphore(cfg.workers)
    watch = CookieWatch(cfg, slots)
    busy: set[int] = set()  # yuklayotgan va navbatda turganlar
    daily = DailyLimit(cfg.daily_limit, cfg.unlimited_users)
    cache: OrderedDict[str, tuple[str, float]] = OrderedDict()  # "kind:id" -> (file_id, oxirgi yuborilgan vaqti)

    if cfg.allowed_users:
        allowed = F.from_user.id.in_(cfg.allowed_users | {cfg.admin})
        dp.message.filter(allowed)
        dp.callback_query.filter(allowed)

    admin = cfg.admin if cfg.cookies else 0

    @dp.startup()
    async def commands(bot: Bot) -> None:
        await show_commands(bot, admin)

    @dp.message(CommandStart())
    async def start(message: Message, bot: Bot) -> None:
        is_admin_chat = bool(admin) and message.chat.id == message.from_user.id == admin
        await message.answer(HELP + (ADMIN_HELP if is_admin_chat else ""))
        if is_admin_chat:
            await show_commands(bot, admin)

    if admin:
        is_admin = (F.from_user.id == admin) & (F.chat.type == "private")
        tasks: set[asyncio.Task] = set()

        @dp.startup()
        async def start_watch(bot: Bot) -> None:
            tasks.add(asyncio.create_task(watch.run(bot)))

        @dp.shutdown()
        async def stop_watch() -> None:
            running = list(tasks)
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)  # brauzer va tunnel ham yopilsin

        @dp.message(is_admin, Command("cookies"))
        async def cookie_status(message: Message, bot: Bot) -> None:
            status = await message.answer("⏳ Tekshiryapman...")
            watch.alerted = True  # javob shu yerda chiqadi, alohida ogohlantirish kerak emas
            state = await watch.check(bot)
            await status.edit_text(COOKIE_STATES[state])

        @dp.message(is_admin, Command("login"))
        async def start_login(message: Message) -> None:
            if watch.cancelled:
                await message.answer("⏳ Kirish allaqachon ochiq, yuqoridagi havoladan foydalaning.")
            elif not login.available():
                await message.answer("Bu serverda brauzer o'rnatilmagan. cookies.txt faylini yuboring.")
            else:
                watch.cancelled = asyncio.Event()
                status = await message.answer("⏳ Serverda brauzer yoqilyapti, 1-2 daqiqa kuting...")
                task = asyncio.create_task(watch.login(status))
                tasks.add(task)
                task.add_done_callback(tasks.discard)

        @dp.callback_query(F.from_user.id == admin, F.data == "login:cancel")
        async def cancel_login(query: CallbackQuery) -> None:
            if watch.cancelled:
                watch.cancelled.set()
            await query.answer()

        @dp.message(is_admin, F.document.file_name.lower().endswith(".txt"))
        async def cookie_file(message: Message, bot: Bot) -> None:
            if (message.document.file_size or 0) > 1024 * 1024:
                await message.answer("📦 Fayl juda katta, bu cookies.txt emas.")
                return
            data = await bot.download(message.document)
            status = await message.answer("⏳ Tekshiryapman...")
            try:
                await message.delete()  # cookie chatda qolmasin
            except TelegramBadRequest:
                log.warning("Cookie xabarini o'chirib bo'lmadi")
            state = await watch.replace(data.read().decode("utf-8", "replace"))
            await status.edit_text(COOKIE_REPLACED[state])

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
                if cfg.cookies and jar.is_dead(str(error)):
                    await watch.dead(query.bot)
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
