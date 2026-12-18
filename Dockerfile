# Single-service deployment for chemical-data-extractor.onrender.com
#
# Architecture (back to the layout that fits the 512MB free tier):
#   1. Stage 1 (node): builds the Next.js UI as a STATIC EXPORT (out/)
#   2. Stage 2 (python): FastAPI engine serves BOTH the API and the static UI
#
# The container runs ONLY Python at runtime — no Node process, no second
# server. uvicorn binds Render's $PORT directly and serves:
#   /api/search, /api/search/{id}, /api/exports/*, /api/health  (engine)
#   /api/analyze                                               (AI analyst, ported to Python)
#   /, /_next/*                                                (static UI)
#
# Build: docker build -t chemical-data-extractor .
# Run:   docker run -p 10000:10000 chemical-data-extractor

# ── Stage 1: build the Next.js UI as a static export ─────────────────────────
FROM node:22-bookworm-slim AS ui-build

WORKDIR /ui

# Install UI dependencies (package-lock.json present → reproducible install)
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# Copy UI sources and build (NEXT_STATIC_EXPORT=1 → static export in out/).
# The app/api route handlers are removed for the export — the Python engine
# implements the same endpoints (search, status, log, exports, health, analyze).
# public/ carries the static assets (documentation PDFs, the batch template)
# that the /resources page links to; Next copies it into the export.
COPY app ./app
COPY components ./components
COPY lib ./lib
COPY public ./public
COPY next.config.js tailwind.config.js postcss.config.js tsconfig.json ./
RUN rm -rf app/api
ENV NEXT_STATIC_EXPORT=1 NEXT_PUBLIC_RUN_RECORDS=1 NEXT_TELEMETRY_DISABLED=1
RUN npm run build

# ── Stage 2: Python runtime — engine + static UI, nothing else ────────────────
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Export retention and the exports disk cap, set in the image so the container
# and the code agree: 24 hours and 1 GB.
#
# MAX_SEARCH_SECONDS=3000 limits a search to 50 minutes.
# The watchdog still kills an engine that goes silent AND idle for
# STALL_TIMEOUT_SECONDS, so a genuinely wedged process cannot hold a slot.
ENV MAX_STORAGE_MB=1024 \
    EXPORT_MAX_AGE_MINUTES=1440 \
    MAX_SEARCH_SECONDS=3000

WORKDIR /app

# Python dependencies for the engine + FastAPI layer
COPY python-api/requirements.txt /app/python-api/requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends libxrender1 libxext6 libsm6 libgl1 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --timeout 90 -r /app/python-api/requirements.txt

# Copy engine code (api/) — imported at runtime via sys.path
COPY api/ /app/api/

# Copy Python API (FastAPI app)
COPY python-api/ /app/python-api/

# Copy the statically exported UI from stage 1
COPY --from=ui-build /ui/out /app/ui-out

WORKDIR /app/python-api

# Render injects PORT; uvicorn binds it directly (the ONLY server process)
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
EXPOSE 10000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD ["python", "-c", "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','10000')+'/api/health',timeout=4)"]

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000}"]
