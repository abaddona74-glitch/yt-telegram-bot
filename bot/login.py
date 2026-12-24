"""/login: serverdagi Firefox'ni vaqtinchalik havola orqali telefonda ochadi va YouTube cookie'sini oladi.

Hech narsa doimiy ishlamaydi: brauzer, ekran va tunnel faqat kirish paytida yonadi, profil oxirida o'chadi.
"""
import asyncio
import contextlib
import logging
import os
import re
import secrets
import shutil
import signal
import tempfile
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, WSMsgType, web

from . import cookies as jar

log = logging.getLogger("bot")
TIMEOUT = 30 * 60
WEB = Path(__file__).parent / "web"
NOVNC = Path(os.getenv("NOVNC_DIR", "/opt/novnc"))
START_URL = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"
_TUNNEL = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com")
PREFS = {
    "browser.aboutwelcome.enabled": False,
    "browser.cache.disk.enable": False,
    "browser.sessionstore.resume_from_crash": False,
    "browser.shell.checkDefaultBrowser": False,
    "datareporting.policy.dataSubmissionEnabled": False,
    "dom.ipc.processCount": 1,  # 1 GB xotirali server uchun
    "fission.autostart": False,
    "signon.rememberSignons": False,
    "toolkit.telemetry.reportingpolicy.firstRun": False,
}


class LoginError(Exception):
    """Matni adminga ko'rsatiladi."""


def available() -> bool:
    return NOVNC.is_dir() and all(map(shutil.which, ("Xvnc", "firefox-esr", "cloudflared")))


def profile_text(profile: Path) -> str:
    try:
        return jar.from_firefox(str(profile))
    except Exception as error:  # Firefox aynan shu payt yozayotgan bo'lishi mumkin
        log.debug("Profil hali o'qilmadi: %s", error)
        return ""


def web_app(token: str, vnc_port: int) -> web.Application:
    """Hamma narsa maxfiy yo'l ostida: tokensiz so'rov 404 oladi."""

    async def index(_: web.Request) -> web.StreamResponse:
        return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})

    async def ping(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def screen(request: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
        await ws.prepare(request)
        reader, writer = await asyncio.open_connection("127.0.0.1", vnc_port)

        async def to_phone() -> None:
            while data := await reader.read(65536):
                await ws.send_bytes(data)
            await ws.close()

        task = asyncio.create_task(to_phone())
        try:
            async for message in ws:
                if message.type is WSMsgType.BINARY:
                    writer.write(message.data)
                    await writer.drain()
        except ConnectionError:
            pass
        finally:
            task.cancel()
            writer.close()
        return ws

    app = web.Application()
    app.add_routes([
        web.get(f"/{token}/", index),
        web.get(f"/{token}/ping", ping),
        web.get(f"/{token}/ws", screen),
        web.static(f"/{token}/novnc", NOVNC),
    ])
    return app


class Session:
    """async with Session() as session: session.url ni oching, keyin await session.wait()."""

    def __init__(self) -> None:
        self.url = ""
        self._processes: list[asyncio.subprocess.Process] = []
        self._tasks: list[asyncio.Task] = []
        self._runner: web.AppRunner | None = None
        self._tmp = tempfile.TemporaryDirectory(prefix="ytbot-login-", ignore_cleanup_errors=True)
        self.profile = Path(self._tmp.name) / "profile"

    async def __aenter__(self) -> "Session":
        try:
            await self._start()
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(self, *_) -> None:
        await self.close()

    async def _spawn(self, *command: str, env: dict | None = None, pipe: bool = False) -> asyncio.subprocess.Process:
        process = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE if pipe else asyncio.subprocess.DEVNULL,
            env=env, start_new_session=True,
        )
        self._processes.append(process)
        return process

    async def _start(self) -> None:
        home = Path(self._tmp.name)
        self.profile.mkdir(mode=0o700)
        prefs = "".join(f'user_pref("{k}", {str(v).lower()});\n' for k, v in PREFS.items())
        (self.profile / "user.js").write_text(prefs, "utf-8")
        # Bolalarga bot tokeni kerak emas
        env = {"PATH": os.environ["PATH"], "HOME": str(home), "DISPLAY": ":99", "LANG": "C.UTF-8"}

        await self._spawn("Xvnc", ":99", "-geometry", "480x860", "-depth", "24", "-rfbport", "5999",
                          "-SecurityTypes", "None", "-localhost", "-AlwaysShared", env=env)
        for _ in range(60):
            with contextlib.suppress(OSError):
                _, writer = await asyncio.open_connection("127.0.0.1", 5999)
                writer.close()
                break
            await asyncio.sleep(0.5)
        else:
            raise LoginError("❌ Server ekrani yonmadi.")
        self.browser = await self._spawn("firefox-esr", "--no-remote", "--profile", str(self.profile),
                                         "--kiosk", START_URL, env=env)

        token = secrets.token_urlsafe(32)
        self._runner = web.AppRunner(web_app(token, 5999), access_log=None)  # tokenli yo'l logga tushmasin
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.url = f"{await self._tunnel(port, env)}/{token}/"

    async def _tunnel(self, port: int, env: dict) -> str:
        process = await self._spawn("cloudflared", "tunnel", "--no-autoupdate", "--protocol", "http2",
                                    "--url", f"http://127.0.0.1:{port}", env=env, pipe=True)

        async def address() -> str:
            found = ""
            async for line in process.stderr:
                if match := _TUNNEL.search(line):
                    found = match.group().decode()
                if found and b"Registered tunnel connection" in line:
                    return found
            raise LoginError("❌ Vaqtinchalik havola ochilmadi (Cloudflare). Birozdan keyin qayta urining.")

        async def drain() -> None:
            async for _ in process.stderr:
                pass

        try:
            url = await asyncio.wait_for(address(), 60)
        except TimeoutError:
            raise LoginError("❌ Vaqtinchalik havola ochilmadi (Cloudflare). Birozdan keyin qayta urining.") from None
        self._tasks.append(asyncio.create_task(drain()))
        # Manzil DNS'da paydo bo'lguncha kutamiz: telefon erta ochsa, xatoni eslab qoladi
        async with ClientSession(timeout=ClientTimeout(total=10)) as http:
            for _ in range(20):
                await asyncio.sleep(3)
                with contextlib.suppress(ClientError, TimeoutError, OSError):
                    async with http.get(url) as reply:
                        if reply.status == 404:  # bizning server javob berdi
                            break
        return url

    async def wait(self, cancelled: asyncio.Event, timeout: float = TIMEOUT, every: float = 4) -> str:
        """Admin kirishini kutadi va cookie matnini qaytaradi."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(cancelled.wait(), every)
                raise LoginError("Bekor qilindi.")
            if jar.logged_in(await asyncio.to_thread(profile_text, self.profile)):
                await asyncio.sleep(every)  # qolgan cookie'lar ham yozilsin
                self._signal(self.browser, signal.SIGTERM)  # endi sessiyadan faqat bot foydalanadi
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.browser.wait(), 20)
                return await asyncio.to_thread(profile_text, self.profile)
            if self.browser.returncode is not None:
                raise LoginError("❌ Serverdagi brauzer yopilib qoldi (xotira yetmagan bo'lishi mumkin). Qayta urining.")
        raise LoginError("⌛ 30 daqiqa ichida kirilmadi, havola yopildi. Kerak bo'lsa, /login ni qayta yuboring.")

    @staticmethod
    def _signal(process: asyncio.subprocess.Process, sig: int) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, sig)

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        for process in self._processes:
            self._signal(process, signal.SIGKILL)
        for process in self._processes:
            await process.wait()
        if self._runner:
            await self._runner.cleanup()
        await asyncio.to_thread(self._tmp.cleanup)
