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

# Pre-download CodeQL query packs so first scan doesn't incur network latency
RUN codeql pack download \
    codeql/java-queries \
    codeql/javascript-queries \
    codeql/python-queries \
    codeql/cpp-queries \
    codeql/csharp-queries \
    codeql/go-queries \
    codeql/ruby-queries \
    codeql/swift-queries

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
