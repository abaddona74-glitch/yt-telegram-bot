import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    token: str
    allowed_users: frozenset[int]
    api_url: str | None
    max_mb: int
    max_duration: int
    workers: int
    cookies: str | None
    proxy: str | None
    daily_limit: int = 20  # 0 = cheklanmagan
    max_queue: int = 10
    unlimited_users: frozenset[int] = frozenset()
    cache_hours: int = 0  # 0 = muddatsiz
    admin: int = 0  # cookie haqidagi xabarlar shu ID ga boradi, 0 = o'chiq
    check_hours: float = 6


def _ids(name: str) -> frozenset[int]:
    return frozenset(map(int, os.getenv(name, "").replace(",", " ").split()))


def load() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN topilmadi: .env faylni to'ldiring")
    api_url = os.getenv("TELEGRAM_API_URL", "").strip() or None
    return Config(
        token=token,
        allowed_users=_ids("ALLOWED_USERS"),
        api_url=api_url,
        # Bulutdagi Bot API 50 MB, lokal Bot API server 2000 MB gacha qabul qiladi.
        max_mb=int(os.getenv("MAX_MB") or (1950 if api_url else 49)),
        max_duration=int(os.getenv("MAX_DURATION_MIN") or 240) * 60,
        workers=int(os.getenv("WORKERS") or 2),
        cookies=os.getenv("COOKIES_FILE", "").strip() or None,
        proxy=os.getenv("PROXY_URL", "").strip() or None,
        daily_limit=int(os.getenv("DAILY_LIMIT") or 20),
        max_queue=int(os.getenv("MAX_QUEUE") or 10),
        unlimited_users=_ids("UNLIMITED_USERS"),
        cache_hours=int(os.getenv("CACHE_HOURS") or 0),
        admin=int(os.getenv("ADMIN_ID") or 0),
        check_hours=float(os.getenv("COOKIE_CHECK_HOURS") or 6),
    )
