# syntax=docker/dockerfile:1
# ── Stage 1: builder (installs deps into a clean layer) ──────────────────────
FROM python:3.12-slim AS builder

WORKDIR /app

# System deps needed to compile some wheels (e.g. asyncpg, cryptography)
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    git \
    libgomp1 \
    libpq-dev

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip \
 && pip install \
    --prefix=/install \
    --prefer-binary \
    --retries 10 \
    --timeout 120 \
    -r requirements.txt


# ── Stage 2: CodeQL runtime ──────────────────────────────────────────────────
FROM python:3.12-slim AS codeql-runtime

WORKDIR /app

ARG CODEQL_VERSION=2.24.2

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
    curl unzip git

RUN --mount=type=cache,target=/tmp/downloads \
    if [ ! -f /tmp/downloads/codeql-linux64.zip ]; then \
        curl -fsSL "https://github.com/github/codeql-cli-binaries/releases/download/v${CODEQL_VERSION}/codeql-linux64.zip" \
        -o /tmp/downloads/codeql-linux64.zip; \
    fi && \
    unzip -q /tmp/downloads/codeql-linux64.zip -d /opt && \
    ln -s /opt/codeql/codeql /usr/local/bin/codeql

ENV CODEQL_PACKS_DIR=/opt/codeql-packs
RUN --mount=type=cache,target=/root/.codeql \
    mkdir -p "${CODEQL_PACKS_DIR}" && \
    codeql pack download --dir="${CODEQL_PACKS_DIR}" \
    -- \
    codeql/java-queries \
    codeql/javascript-queries \
    codeql/python-queries \
    codeql/cpp-queries \
    codeql/csharp-queries \
    codeql/go-queries \
    codeql/ruby-queries

RUN test -d "${CODEQL_PACKS_DIR}" && \
    find /opt/codeql "${CODEQL_PACKS_DIR}" -name '*security-and-quality.qls' -print -quit | grep -q .

# ── Stage 3: runtime ──────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

WORKDIR /app

# Runtime system deps only
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    default-jdk \
    git \
    golang-go \
    gpg \
    libicu-dev \
    libgomp1 \
    libpq5 \
    make \
    maven \
    ninja-build \
    nodejs \
    npm \
    pkg-config \
    unzip \
    # On Debian, nodejs installs as 'nodejs' binary, but CodeQL's TypeScript
    # extractor (AutoBuild.java) spawns 'node' specifically — create the symlink.
    && ln -sf /usr/bin/nodejs /usr/local/bin/node \
    && node --version

# C# CodeQL database creation needs a working dotnet SDK. The CodeQL C# autobuild
# tooling also depends on ICU at runtime, installed above via libicu-dev.
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    set -eux; \
    . /etc/os-release; \
    curl -fsSL "https://packages.microsoft.com/config/debian/${VERSION_ID}/packages-microsoft-prod.deb" -o /tmp/packages-microsoft-prod.deb; \
    dpkg -i /tmp/packages-microsoft-prod.deb; \
    rm /tmp/packages-microsoft-prod.deb; \
    apt-get update; \
    apt-get install -y --no-install-recommends dotnet-sdk-8.0; \
    dotnet --info

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# CodeQL runtime for the in-process SCA module.
ENV CODEQL_PACKS_DIR=/opt/codeql-packs
COPY --from=codeql-runtime /opt/codeql /opt/codeql
COPY --from=codeql-runtime /opt/codeql-packs /opt/codeql-packs
RUN ln -sf /opt/codeql/codeql /usr/local/bin/codeql && \
    codeql version && \
    find /opt/codeql "${CODEQL_PACKS_DIR}" -name '*security-and-quality.qls' -print -quit | grep -q .

# Copy application source
COPY . .

# Directories for repos, scans, and profile pictures (mounted as volumes in compose)
RUN mkdir -p /data/repos /data/profile_pictures /data/sca && \
    chmod 755 /data/repos /data/profile_pictures /data/sca

EXPOSE 8000

# entrypoint: run migrations then start uvicorn
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
