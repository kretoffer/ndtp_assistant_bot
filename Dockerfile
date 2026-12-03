# syntax=docker/dockerfile:1.7
# Production image for the Telegram bot.
# Python 3.13 is required: the code uses 3.12+ syntax and the runtime is pinned
# to the same version the CI checks use.
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Minsk \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=131072

# tzdata is required so that APScheduler and date.today() keep the same local
# time as the previous deployment (daily reminders run at 12:00 local time).
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata \
    && ln -snf "/usr/share/zoneinfo/$TZ" /etc/localtime \
    && printf '%s\n' "$TZ" > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# Stable unprivileged identity, shared with the VPS import procedure.
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /app \
       --shell /usr/sbin/nologin app \
    && mkdir -p /app/logs /data \
    && chown 10001:10001 /app /app/logs /data

WORKDIR /app

# Dependencies are a separate layer: changing application code does not
# reinstall them.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Only the runtime files are copied. The database and parser caches are not
# part of the image; they live in the Docker volume mounted at /data.
COPY --chown=10001:10001 main.py config.py database.py logger.py notify_users.py ./
COPY --chown=10001:10001 handlers ./handlers
COPY --chown=10001:10001 keyboards ./keyboards
COPY --chown=10001:10001 parser ./parser
COPY --chown=10001:10001 tools ./tools
COPY --chown=10001:10001 img ./img

# Fail the build if a database or its sidecar files slipped into the context.
RUN ! find /app -type f \( \
        -name '*.db' -o -name '*.db-journal' -o -name '*.db-wal' -o -name '*.db-shm' \
        -o -name '*.sqlite' -o -name '*.sqlite3' -o -name '*-wal' -o -name '*-shm' \
    \) | grep -q .

USER 10001:10001

# Long Polling uses only outgoing connections: no port is exposed.
STOPSIGNAL SIGTERM
CMD ["python", "-u", "main.py"]
