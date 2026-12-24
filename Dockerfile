FROM python:3.13-slim
# Firefox, Xvnc, noVNC va cloudflared faqat /login paytida ishlaydi
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg firefox-esr tigervnc-standalone-server fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY --from=cloudflare/cloudflared:latest /usr/local/bin/cloudflared /usr/local/bin/cloudflared
ADD https://registry.npmjs.org/@novnc/novnc/-/novnc-1.7.0.tgz /tmp/novnc.tgz
RUN mkdir /opt/novnc && tar -xzf /tmp/novnc.tgz -C /opt/novnc --strip-components=1 --no-same-owner && rm /tmp/novnc.tgz
# yt-dlp YouTube uchun JavaScript runtime talab qiladi
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot ./bot
# Volume shu papkaning egasini oladi: bot cookie'ni o'zi yangilaydi
RUN useradd -m -u 1000 app && install -d -o app -g app -m 700 /data
USER app
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "bot"]
