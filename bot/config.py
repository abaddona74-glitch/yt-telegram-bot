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


def load() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN topilmadi: .env faylni to'ldiring")
    api_url = os.getenv("TELEGRAM_API_URL", "").strip() or None
    users = os.getenv("ALLOWED_USERS", "").replace(",", " ").split()
    return Config(
        token=token,
        allowed_users=frozenset(map(int, users)),
        api_url=api_url,
        # Bulutdagi Bot API 50 MB, lokal Bot API server 2000 MB gacha qabul qiladi.
        max_mb=int(os.getenv("MAX_MB") or (1950 if api_url else 49)),
        max_duration=int(os.getenv("MAX_DURATION_MIN") or 240) * 60,
        workers=int(os.getenv("WORKERS") or 2),
        cookies=os.getenv("COOKIES_FILE", "").strip() or None,
        proxy=os.getenv("PROXY_URL", "").strip() or None,
    )
