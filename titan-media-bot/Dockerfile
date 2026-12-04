FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 HOME=/home/media DISPLAY=:99 PLAYWRIGHT_BROWSERS_PATH=/home/media/.cache/ms-playwright
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg nodejs npm xvfb x11vnc xauth fluxbox fonts-dejavu-core tini ca-certificates && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 10001 media && mkdir -p /app /data && chown -R media:media /app /data
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && python -m playwright install-deps chromium
USER media
RUN python -m playwright install chromium && phantomwright_driver install chromium
COPY --chown=media:media . /app
WORKDIR /data
ENTRYPOINT ["/usr/bin/tini","--","/bin/sh","/app/entrypoint.sh"]
CMD ["python","/app/bot.py"]
