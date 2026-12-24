#!/usr/bin/env bash
# YouTube akkauntini ulash: serverdagi Firefox'da kirasiz, bot shu sessiyadan foydalanadi.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

finish() {
  docker compose --profile login rm -sf login >/dev/null 2>&1 || true
  docker compose up -d bot
}
trap finish EXIT

docker compose stop bot # kuchsiz serverda Firefox'ga xotira bo'shatamiz
docker compose --profile login up -d login

cat <<'T'

1. Kompyuteringizda YANGI terminal oching va serverga shu qo'shimcha bilan kiring:
     ssh -L 5800:localhost:5800 <odatdagi ssh parametrlaringiz>
2. Brauzerda oching: http://localhost:5800  (kuchsiz serverda 1-2 daqiqa kuting)
3. YouTube'ga ALOHIDA akkaunt bilan kiring (asosiy akkauntingiz emas).
4. O'ng yuqorida akkaunt rasmi ko'ringach, shu yerga qayting.

T
read -rp "Kirib bo'lgach Enter bosing... " _
docker compose --profile login stop -t 60 login
docker compose --profile login run --rm -T connect
