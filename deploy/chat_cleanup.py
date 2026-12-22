#!/usr/bin/env python3
"""chat serverining diskidan YouTube bot yuborgan eski fayllarni o'chiradi (root, systemd timer orqali).

Fayl faqat shunda o'chadi: uni shu bot yuborgan, 24 soatdan o'tgan va bazada undan boshqa hech kim
(uzatilgan xabar, rejalangan xabar, avatar) foydalanmayapti. Bot fayllari ro'yxati alohida saqlanadi,
shuning uchun xabari o'chirilgan fayllar ham tozalanadi. --dry-run hech narsani o'chirmaydi.
"""
import re
import subprocess
import sys
import time
from pathlib import Path

BOT = "youtube_download_bot"
HOURS = 24
UPLOADS = Path("/opt/chat/server/uploads")
LEDGER = Path("/opt/yt-telegram-bot/chat-files.txt")
NAME = re.compile(r"\d+-\d+\.\w{1,5}", re.ASCII)

SENT = f"""
select m."fileUrl" from "Message" m join "User" u on u.id = m."senderId"
  where u."isBot" and u.username = '{BOT}' and m."fileUrl" is not null
union select m."fileUrl" from "GroupMessage" m join "User" u on u.id = m."senderId"
  where u."isBot" and u.username = '{BOT}' and m."fileUrl" is not null
"""
OLD = f"""u."isBot" and u.username = '{BOT}'
  and m."createdAt" < (now() at time zone 'utc') - interval '{HOURS} hours'"""
IN_USE = f"""
select unnest(array[m."fileUrl", m."thumbUrl"]) from "Message" m join "User" u on u.id = m."senderId" where not ({OLD})
union select unnest(array[m."fileUrl", m."thumbUrl"]) from "GroupMessage" m join "User" u on u.id = m."senderId" where not ({OLD})
union select unnest(array["fileUrl", "thumbUrl"]) from "ScheduledMessage"
union select "avatarUrl" from "User"
union select "avatarUrl" from "Group"
"""


def names(sql: str) -> set[str]:
    out = subprocess.run(
        ["runuser", "-u", "postgres", "--", "psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", "chat_app", "-At", "-c", sql],
        check=True, capture_output=True, text=True, timeout=60, cwd="/",
    ).stdout
    return {line.rsplit("/", 1)[-1] for line in out.splitlines() if line}


def main() -> None:
    dry = "--dry-run" in sys.argv
    known = set(LEDGER.read_text().split()) if LEDGER.exists() else set()
    known |= {name for name in names(SENT) if NAME.fullmatch(name)}
    in_use = names(IN_USE)  # xato bo'lsa, shu yerda to'xtaydi va hech narsa o'chmaydi
    left, freed, removed = set(), 0, 0
    for name in known:
        path = UPLOADS / name
        if not path.is_file():
            continue
        stat = path.stat()
        if name in in_use or time.time() - stat.st_mtime < HOURS * 3600:
            left.add(name)
            continue
        if dry:
            left.add(name)
        else:
            path.unlink()
        removed += 1
        freed += stat.st_size
    if not dry:
        temp = LEDGER.with_suffix(".tmp")
        temp.write_text("".join(f"{name}\n" for name in sorted(left)))
        temp.replace(LEDGER)
    print(f"{'sinov: ' if dry else ''}o'chirildi {removed} ta, {freed / 1e6:.1f} MB; kutmoqda {len(left)} ta")


if __name__ == "__main__":
    main()
