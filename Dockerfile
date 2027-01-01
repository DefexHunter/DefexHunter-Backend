# The compilers and CodeQL live in a separate, versioned image that changes rarely:
#   docker compose build sca-toolchain
# Keep this tag in sync with docker-compose.yml.
ARG SCA_TOOLCHAIN_IMAGE=ghcr.io/defexhunter/sca-toolchain:codeql-2.24.2-r1
FROM ${SCA_TOOLCHAIN_IMAGE}

WORKDIR /app

# Dependencies before source, so code changes do not reinstall them.
COPY requirements.txt .
RUN pip install \
    --no-cache-dir \
    --prefer-binary \
    --root-user-action=ignore \
    --retries 10 \
    --timeout 120 \
    -r requirements.txt

COPY . .

# Directories for repos, scans, and profile pictures (mounted as volumes in compose)
RUN mkdir -p /data/repos /data/profile_pictures /data/sca && \
    chmod 755 /data/repos /data/profile_pictures /data/sca

EXPOSE 8000

# entrypoint: run migrations then start uvicorn
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
