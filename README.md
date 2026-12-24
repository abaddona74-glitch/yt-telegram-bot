# YouTube Telegram bot

YouTube havolasini yuborasiz, bot video (360p–1080p, MP4) yoki audio (M4A) qaytaradi. Reklama va majburiy obuna yo'q.

- **Bot:** [@tgosender_bot](https://t.me/tgosender_bot)
- **Render:** https://yt-telegram-bot-kw95.onrender.com ([holat](https://yt-telegram-bot-kw95.onrender.com/healthz))

> ⚠️ Hozircha Render'da yuklash ishlamayapti: YouTube server IP'sini bloklaydi (`Sign in to confirm you're not a bot`).

## Ishga tushirish

1. [@BotFather](https://t.me/BotFather) → `/newbot` → tokenni oling.
2. Serverda:

```bash
cp .env.example .env   # BOT_TOKEN ni yozing
docker compose up -d --build
docker compose logs -f bot
```

Domen, port yoki webhook kerak emas (long polling).

## Render'da tekin ishga tushirish

1. [Render](https://dashboard.render.com/blueprints) → **New Blueprint Instance** → shu repo. `BOT_TOKEN` va `ALLOWED_USERS` ni so'raydi.
2. Uptime monitor (UptimeRobot, cron-job.org) har 5 daqiqada `https://<nom>.onrender.com/healthz` ga so'rov yuborsin, aks holda servis 15 daqiqada uxlaydi.

Tekin tarif: 512 MB RAM, 0.1 CPU, oyiga 750 soat (bitta servisga yetadi) va 5 GB chiquvchi trafik. Bir token bilan ikki joyda bot yurgizmang: Telegram `Conflict` xatosini beradi.

## YouTube akkauntini ulash

YouTube server IP'siga ishonmasa, bot akkaunt orqali yuklaydi. Alohida akkaunt oching: asosiysi cheklanib qolishi mumkin.

Botga `/login` yuboring (faqat `ADMIN_ID` uchun). Bot serverda Firefox'ni yoqadi va 30 daqiqalik maxfiy havola beradi. Telefonda ochib, YouTube'ga kirasiz, cookie'ni bot o'zi oladi va brauzerni yopadi. Havola Cloudflare tunnel orqali ishlaydi, serverda port ochish shart emas.

- YouTube cookie'ni yangilasa, bot yangisini o'zi saqlaydi.
- `.env` da `ADMIN_ID` bo'lsa, bot cookie'ni har 6 soatda (`COOKIE_CHECK_HOURS`) tekshiradi va eskirsa sizga yozadi. `/cookies` hozirgi holatni ko'rsatadi.
- Zaxira yo'l: yangi `cookies.txt` faylini botga yuboring. Bot uni tekshiradi, ishlasa qo'yadi va xabarni o'chiradi. Faqat `ADMIN_ID` dan qabul qiladi.
- Render'ning tekin tarifida `/login` ga xotira yetmaydi: cookie faylini Secret File qilib qo'shing va `COOKIES_FILE` ga yo'lini yozing.

## 50 MB dan katta fayllar

Oddiy Bot API 50 MB gacha fayl yuboradi. 2 GB gacha oshirish uchun [my.telegram.org](https://my.telegram.org) dan `api_id` va `api_hash` oling, `.env` dagi `TELEGRAM_*` qatorlarini oching va:

```bash
docker compose --profile big up -d --build
```

## Muammolar

- **"YouTube server IP'sini cheklagan"** (`Sign in to confirm you're not a bot`, 429): Render/AWS kabi data-markaz IP'larida uchraydi. Ikki yechim bor, birga yoki alohida ishlatish mumkin:
  - **Proxy** (tavsiya etiladi, Render'da cookie muddati tez tugaydi): residential/datacenter HTTP yoki SOCKS5 proxy oling, `.env` dagi `PROXY_URL` ga yozing, masalan `http://user:pass@host:port` yoki `socks5://host:port`. Bot shu orqali faqat YouTube'ga ulanadi (Telegram API'ga emas).
  - **Akkaunt ulash**: pastdagi bo'limga qarang.
- **Hamma video birdan ishlamay qoldi**: YouTube o'zgargan, yt-dlp ni yangilang: `docker compose build --no-cache --pull && docker compose up -d`

## Test

```bash
pip install -r requirements.txt pytest && python -m pytest -q
```

Faqat yuklab olishga haqqingiz bor kontent uchun ishlating: YouTube shartlari ruxsatsiz yuklab olishni cheklaydi.
