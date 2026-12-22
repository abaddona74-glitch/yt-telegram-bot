# YouTube Telegram bot

YouTube havolasini yuborasiz, bot video (360p–1080p, MP4) yoki audio (M4A) qaytaradi. Reklama va majburiy obuna yo'q.

## Ishga tushirish

1. [@BotFather](https://t.me/BotFather) → `/newbot` → tokenni oling.
2. Serverda:

```bash
cp .env.example .env   # BOT_TOKEN ni yozing
docker compose up -d --build
docker compose logs -f bot
```

Domen, port yoki webhook kerak emas (long polling).

## 50 MB dan katta fayllar

Oddiy Bot API 50 MB gacha fayl yuboradi. 2 GB gacha oshirish uchun [my.telegram.org](https://my.telegram.org) dan `api_id` va `api_hash` oling, `.env` dagi `TELEGRAM_*` qatorlarini oching va:

```bash
docker compose --profile big up -d --build
```

## Muammolar

- **"YouTube server IP'sini cheklagan"**: data-markaz IP'larida (masalan AWS) uchraydi. Alohida akkaunt cookies faylini konteynerga ulang va `COOKIES_FILE` ga yo'lini yozing. Asosiy akkauntingizni ishlatmang, bloklanishi mumkin.
- **Hamma video birdan ishlamay qoldi**: YouTube o'zgargan, yt-dlp ni yangilang: `docker compose build --no-cache --pull && docker compose up -d`

## Test

```bash
pip install -r requirements.txt pytest && python -m pytest -q
```

Faqat yuklab olishga haqqingiz bor kontent uchun ishlating: YouTube shartlari ruxsatsiz yuklab olishni cheklaydi.
