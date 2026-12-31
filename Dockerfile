FROM node:22-bookworm-slim AS nodejs

FROM python:3.11-slim-bookworm

# FFmpeg нужен для голосового потока. Node.js 22+ нужен yt-dlp-ejs для
# полноценного извлечения YouTube (JS-челленджи и форматы).
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libffi-dev \
    libnacl-dev \
    libstdc++6 \
    libatomic1 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=nodejs /usr/local/bin/node /usr/local/bin/node

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Директории для локальной музыки и персистентной БД
RUN mkdir -p /app/music_library /app/data

# Healthcheck: /tmp/bot_health обновляется каждые 30 секунд.
# Контейнер считается unhealthy, если файл старше 90 секунд.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import os,time; t=os.path.getmtime('/tmp/bot_health'); exit(0 if time.time()-t<90 else 1)"

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV YTDL_JS_RUNTIME=node

CMD ["python", "-u", "main.py"]
