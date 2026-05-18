FROM python:3.12-slim

WORKDIR /app

ARG CODEQL_VERSION=2.24.2

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl unzip git && \
    rm -rf /var/lib/apt/lists/*

RUN curl -fsSL "https://github.com/github/codeql-cli-binaries/releases/download/v${CODEQL_VERSION}/codeql-linux64.zip" \
    -o /tmp/codeql.zip && \
    unzip -q /tmp/codeql.zip -d /opt && \
    rm /tmp/codeql.zip && \
    ln -s /opt/codeql/codeql /usr/local/bin/codeql

# Pre-download CodeQL query packs so runtime scans never need registry access.
ENV CODEQL_PACKS_DIR=/opt/codeql-packs
RUN mkdir -p "${CODEQL_PACKS_DIR}" && \
    codeql pack download --dir="${CODEQL_PACKS_DIR}" \
    -- \
    codeql/java-queries \
    codeql/javascript-queries \
    codeql/python-queries \
    codeql/cpp-queries \
    codeql/csharp-queries \
    codeql/go-queries \
    codeql/ruby-queries \
    codeql/swift-queries

RUN test -d "${CODEQL_PACKS_DIR}" && \
    find /opt/codeql "${CODEQL_PACKS_DIR}" -name '*security-and-quality.qls' -print -quit | grep -q .

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
