# Static-analysis toolchain: Python, compilers and CodeQL. No application code.
#
# The API image builds FROM this one, so these downloads only happen when this
# file changes. After any change, bump the tag in docker-compose.yml and in the
# root Dockerfile. See docs/DOCKER_TOOLCHAIN_REPORT.md.

# Pinned by digest so a new upstream tag cannot invalidate every layer below.
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# ── CodeQL bundle (CLI plus the query packs released with it) ─────────────────
FROM ${PYTHON_IMAGE} AS codeql

ARG CODEQL_VERSION=2.24.2
ARG CODEQL_BUNDLE_SHA256=90898365e1c8ba1f53e7fbe97e1f289ddbce19ca55a3b92571a900b2d20bb13a

RUN apt-get -o Acquire::Retries=10 update \
 && apt-get -o Acquire::Retries=10 install -y --no-install-recommends ca-certificates curl zstd \
 && rm -rf /var/lib/apt/lists/*

# The loop resumes a partial download instead of restarting it.
RUN set -eu; \
    url="https://github.com/github/codeql-action/releases/download/codeql-bundle-v${CODEQL_VERSION}/codeql-bundle-linux64.tar.zst"; \
    n=0; \
    until curl -fsSL --connect-timeout 15 --speed-limit 1024 --speed-time 60 -C - -o /tmp/codeql.tar.zst "$url"; do \
        n=$((n + 1)); [ "$n" -lt 30 ] || exit 1; \
        echo "CodeQL download interrupted, resuming (attempt $n)"; sleep 5; \
    done; \
    echo "${CODEQL_BUNDLE_SHA256}  /tmp/codeql.tar.zst" | sha256sum -c -; \
    tar --zstd -xf /tmp/codeql.tar.zst -C /opt; \
    rm /tmp/codeql.tar.zst

# ── Toolchain ─────────────────────────────────────────────────────────────────
FROM ${PYTHON_IMAGE} AS toolchain

# Separate layers, so a failed download does not discard the ones before it.
RUN apt-get -o Acquire::Retries=10 update \
 && apt-get -o Acquire::Retries=10 install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    git \
    gpg \
    libgomp1 \
    libicu-dev \
    libpq5 \
    make \
    ninja-build \
    pkg-config \
    unzip \
 && rm -rf /var/lib/apt/lists/*

RUN apt-get -o Acquire::Retries=10 update \
 && apt-get -o Acquire::Retries=10 install -y --no-install-recommends default-jdk maven golang-go \
 && rm -rf /var/lib/apt/lists/*

# CodeQL's TypeScript extractor runs `node`, hence the symlink.
RUN apt-get -o Acquire::Retries=10 update \
 && apt-get -o Acquire::Retries=10 install -y --no-install-recommends nodejs npm \
 && rm -rf /var/lib/apt/lists/* \
 && ln -sf /usr/bin/nodejs /usr/local/bin/node \
 && node --version

# C# database creation needs a working dotnet SDK (ICU is installed above).
RUN set -eu; \
    . /etc/os-release; \
    curl -fsSL --retry 10 --retry-all-errors --connect-timeout 15 \
        "https://packages.microsoft.com/config/debian/${VERSION_ID}/packages-microsoft-prod.deb" -o /tmp/ms.deb; \
    dpkg -i /tmp/ms.deb; \
    rm /tmp/ms.deb; \
    apt-get -o Acquire::Retries=10 update; \
    apt-get -o Acquire::Retries=10 install -y --no-install-recommends dotnet-sdk-8.0; \
    rm -rf /var/lib/apt/lists/*; \
    dotnet --version

COPY --from=codeql /opt/codeql /opt/codeql

# The app reads query packs from CODEQL_PACKS_DIR; the bundle keeps them in qlpacks.
ENV CODEQL_PACKS_DIR=/opt/codeql-packs
RUN set -eu; \
    ln -s /opt/codeql/qlpacks "${CODEQL_PACKS_DIR}"; \
    ln -s /opt/codeql/codeql /usr/local/bin/codeql; \
    codeql version; \
    for lang in java javascript python cpp csharp go ruby; do \
        find "${CODEQL_PACKS_DIR}/" -name "${lang}-security-and-quality.qls" | grep -q . \
            || { echo "missing CodeQL suite: ${lang}"; exit 1; }; \
    done
