# ── Stage 1: builder (installs deps into a clean layer) ──────────────────────
FROM python:3.13-slim AS builder

WORKDIR /app

# System deps needed to compile some wheels (e.g. asyncpg, cryptography)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip \
 && pip install --prefix=/install --no-cache-dir -r requirements.txt


# ── Stage 2: runtime ──────────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime

WORKDIR /app

# Runtime system deps only
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    git \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application source
COPY . .

# Directories for repos, scans, and profile pictures (mounted as volumes in compose)
RUN mkdir -p /data/repos /data/profile_pictures /data/sca && \
    chmod 755 /data/repos /data/profile_pictures /data/sca

EXPOSE 8000

# entrypoint: run migrations then start uvicorn
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]

