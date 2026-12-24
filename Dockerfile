FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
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
