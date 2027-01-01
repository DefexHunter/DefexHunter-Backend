# DefexHunter Backend

DefexHunter now runs primarily as one FastAPI backend with one main PostgreSQL database.
The default local stack is the root `api` plus `db`. Legacy ML, FL, SCA, and requirements-analysis containers are still available only as optional fallback profiles during the migration.

## Current Structure

```text
DefexHunter-Backend/
├── app/
│   ├── main.py
│   ├── api/
│   ├── core/
│   ├── db/
│   ├── shared/
│   └── modules/
│       ├── auth/
│       ├── projects/
│       ├── repositories/
│       ├── metrics/
│       ├── defect_prediction/
│       ├── static_analysis/
│       ├── scans/
│       ├── fuzzy_logic/
│       ├── textual_analysis/
│       └── diagram_analysis/
├── migrations/
├── tests/
├── services/                  # legacy fallback code during migration
├── docker-compose.yml
├── Dockerfile
└── .env.example
```

## Prerequisites

- Python 3.11+
- Docker Desktop
- Git

## Environment

1. Copy `.env.example` to `.env`.
2. Fill in the GitHub OAuth, email, and LLM values you actually use.
3. Keep model files out of git; the default compose mounts `./model` into the backend container at `/app/model`.

Important directories used by the backend:

- repos: `/data/repos`
- profile pictures: `/data/profile_pictures`
- static-analysis cache/workspace: `/data/sca`

On Docker deployments, profile pictures are files, not database rows. The
database stores only the URL path, while the image bytes are stored in the
`defexhunter_profile_pictures_data` Docker volume mounted at
`/data/profile_pictures`. Back up this volume on DigitalOcean Droplets and do
not use `docker compose down -v` unless you intentionally want to delete
uploaded profile pictures.

If an older deployment used Compose's auto-generated volume name, migrate the
existing data before recreating the stack with the explicit volume names in this
repository. For example, copy from
`<old-compose-project>_profile_pictures_data` into
`defexhunter_profile_pictures_data`.

## Default Local Run

Build the static-analysis toolchain once per machine. It holds the compilers and CodeQL, so the
first build is a large download. The API image build fails without it.

```bash
docker compose build sca-toolchain
```

Start the normal backend stack:

```bash
docker compose up -d db api
```

Saved changes in `app/` reload in the running container. Rebuild only when `requirements.txt` changes.
See `docs/DOCKER_TOOLCHAIN_REPORT.md` for details.

The API container runs Alembic on startup, then serves the app on `http://localhost:8000`.

Useful endpoints:

- health: `GET /health`
- docs: `GET /docs`
- auth: `/api/v1/auth/*`
- projects: `/api/v1/projects/*`
- project scans: `/api/v1/projects/{project_id}/sca/*`
- project defect prediction: `/api/v1/projects/{project_id}/predict`
- project risk assessment: `/api/v1/projects/{project_id}/risk-assess`
- requirements analysis: `/api/v1/requirements/*`
- diagram analysis: `/api/v1/diagram-validation/*`

## Optional Legacy Profiles

These are migration fallbacks, not the default runtime:

```bash
docker compose --profile legacy-ml up -d ml
docker compose --profile legacy-fl up -d fl
docker compose --profile legacy-sca up -d sca-db sca
docker compose --profile legacy-requirements up -d requirements_analysis
```

Use them only when you explicitly need to compare old behavior or keep a rollback path during migration work.

## Local Python Run

If you are running without Docker:

```bash
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

## Docker Commands

Start the backend stack:

```bash
docker compose up -d db api
```

Rebuild the API image and recreate the API container after dependency changes:

```bash
docker compose up -d --build api
```

Check container status:

```bash
docker compose ps
```

Follow API logs:

```bash
docker compose logs -f api
```

Run a quick health check:

```bash
curl http://localhost:8000/health
```

Stop the stack:

```bash
docker compose down
```

Stop the stack and remove named volumes, including the local PostgreSQL data volume:

```bash
docker compose down -v
```

## Tests

Run tests inside the backend Docker container. The current compose override bind-mounts `app/`, `tests/`, `migrations/`, and `alembic.ini`; root-level files such as `pytest.ini` may not be visible in an already-running container until the image/container is rebuilt. For reliable runs in the current container, use `PYTHONPATH=/app`.

Run the full test suite:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest -q'
```

Run only unit tests:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest tests/unit tests/defect_prediction -q'
```

Run integration-focused API tests:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest tests/auth tests/projects tests/diagram_analysis tests/dashboard -q'
```

Run requirements/textual-analysis tests:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest tests/textual_analysis -q'
```

Collect tests without running them:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest --collect-only -q'
```

Run one test file:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest tests/auth/test_auth_api.py -q'
```

Run one test by name:

```bash
docker compose exec -T api sh -c 'PYTHONPATH=/app pytest tests/auth/test_auth_api.py -q -k profile_picture'
```

Current verified result:

```text
91 tests collected
```

## Notes

- The root app now owns prediction, fuzzy logic, requirements analysis, scans, and project orchestration paths in-process.
- `services/` still exists as a migration and fallback area for code that has not been physically removed yet.
