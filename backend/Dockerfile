# Base image pinned by digest, with the tag kept next to it for humans.
# This pins the base layer only; `apt-get` and `requirements.txt` still
# resolve at build time. See "Pinned container base images" in
# CONTRIBUTING.md for how to bump a digest.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Deno JS runtime required by yt-dlp[default] (EJS) for YouTube extraction.
# `bin` is a rolling tag with no version in it, so Dependabot never refreshes
# this digest: it holds Deno at the version the tag pointed to when it was
# pinned. yt-dlp needs a current Deno to run YouTube's player JS, so refresh
# this digest by hand first if YouTube ingestion starts failing.
# See "Pinned container base images" in CONTRIBUTING.md.
COPY --from=denoland/deno:bin@sha256:b507583d3c68ba69f3ed2ce5969ae5b8b70f43421c781279c7aea06435263543 /deno /usr/local/bin/deno

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# Run pending migrations, then serve. `sh -c` keeps this portable between
# Docker Desktop on Windows and the Docker engine inside WSL.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
