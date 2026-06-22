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

## Default Local Run

Start the normal backend stack:

```bash
docker compose up -d db api
```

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

## Tests

The test suite is organized under `tests/` by module. Real DB-backed API and repository tests were added during the migration work, including coverage for:

- auth
- projects
- defect prediction
- scans
- fuzzy logic
- textual analysis
- static analysis helpers

Run tests locally with the repo tooling already added for this project:

```powershell
.\tools\run_tests.ps1
```

## Notes

- The root app now owns prediction, fuzzy logic, requirements analysis, scans, and project orchestration paths in-process.
- `services/` still exists as a migration and fallback area for code that has not been physically removed yet.
