# DefexHunter Modular Monolith Migration Plan

## 1. Current Architecture Analysis

DefexHunter is currently a hybrid FastAPI system: the root app in `app/main.py` is partly a modular monolith and partly an API gateway.

Existing folders/modules:

- `app/`: root FastAPI app, global config, CORS, DB session, JWT/security helpers, API router registration.
- `services/auth`: user auth, GitHub OAuth, JWT refresh tokens, profile pictures, email verification remnants.
- `services/project`: project CRUD, GitHub repo/branch access, repo cloning, metrics extraction, orchestration of ML/SCA/FL.
- `services/ml`: separate FastAPI prediction service with its own config, schemas, Dockerfile, and model artifact mount.
- `services/sca`: separate FastAPI static analysis service with CodeQL runtime, its own DB session, SCA DB, cache volumes, Dockerfile, and tests.
- `services/fl`: separate FastAPI fuzzy risk service, mostly stateless.
- `services/requirements_analysis`: separate FastAPI textual artifact analysis service.
- `services/diagram_validation`: already imported directly into the root backend, mostly stateless.

Current communication flow:

- Frontend/client calls root backend on port `8000`.
- `/api/v1/auth`, `/api/v1/projects`, and `/api/v1/diagram-validation` run inside the root app.
- `/api/v1/ml/*`, `/api/v1/sca/*`, and `/api/v1/fl/*` are reverse-proxied from the root app to local service containers.
- Project risk flow currently reads metrics from the main DB, calls ML over HTTP, optionally calls SCA over HTTP, normalizes paths, then calls FL over HTTP.
- SCA stores scans in a separate `sca-db`, runs CodeQL and optional LLM enrichment in background tasks, and exposes scan polling.
- Requirements analysis is started in Docker Compose but is not wired into the root API router.

Database usage:

- Main DB uses Alembic and owns `users`, `email_verifications`, `refresh_tokens`, `projects`, and `file_metrics`.
- SCA owns `scan_analyses` in a separate database and creates/patches schema at startup instead of using Alembic.
- ML, FL, diagram validation, and requirements analysis do not currently persist business data.

Docker today:

- Root `docker-compose.yml` runs `api`, `db`, `ml`, `fl`, `sca`, `sca-db`, and `requirements_analysis`.
- Separate compose files also exist under `services/` and `services/sca/`.
- Internal service ports are exposed publicly.
- Python versions and dependencies differ between root and service images.
- Environment is split across root `.env` and service-level `.env` files.

Main weaknesses and risks:

- Local modules communicate over HTTP even when they are deployed together.
- `project` routes contain orchestration/business logic and know too much about ML, SCA, FL, auth tokens, and path matching.
- `app.core.deps` imports auth repository/model directly, so “core” depends on a business module.
- SCA has a separate DB lifecycle and no root Alembic migration.
- Repo cloning logic exists in more than one place.
- Contracts are duplicated instead of shared intentionally through internal DTOs.
- Docker/env config is fragmented, with duplicate compose files and hardcoded development defaults.
- README/API docs are stale compared with the implemented auth routes.
- `.env` files are present in the workspace and root `.gitignore` does not currently ignore `.env`, which is a secret-management risk.

## 2. Target Modular Monolith Architecture

Target shape: one public FastAPI backend application, one primary PostgreSQL database, internal modules, and adapters for external tools/services.

Proposed package structure, keeping the existing `services/` package name at first to avoid a risky mass rename:

```text
app/
  main.py
  api/router.py
  core/              # config, security primitives, auth dependency wiring
  db/                # engine/session/Alembic metadata registration
  shared/            # only generic errors, DTO bases, event bus, job runner

services/
  auth/
  projects/
  repository_integration/
  metrics/
  static_analysis/
  prediction/
  risk_assessment/
  requirements_analysis/
  diagram_analysis/
  reports/
  dashboard/
  admin/
```

Module responsibilities and data ownership:

- `auth`: users, refresh tokens, OAuth state, encrypted GitHub token access, roles, profile pictures.
- `projects`: project records and project lifecycle only.
- `repository_integration`: GitHub API, branch lookup, clone/fetch adapters, source references.
- `metrics`: JM1 extraction and `file_metrics`.
- `prediction`: model artifact loading and defect prediction; no DB ownership initially.
- `static_analysis`: CodeQL/SCA scan lifecycle and `scan_analyses`.
- `risk_assessment`: fuzzy risk calculation from prediction + SCA inputs; no DB initially.
- `requirements_analysis`: document extraction and textual analysis; no DB initially.
- `diagram_analysis`: diagram parsing, validation, scoring; no DB initially.
- `dashboard`: read-only aggregation APIs over module application services.
- `reports`: report assembly/export using read models from other modules.
- `admin`: admin/config/system health APIs.

Allowed dependency direction:

- `routes/controllers -> application services -> domain logic -> ports -> infrastructure adapters`.
- Modules may call another module only through public contracts/application services.
- No module may import another module’s repository, SQLAlchemy model, or internal helper.
- `app.core` must not depend on business repositories; auth-specific user lookup should move behind an auth contract.
- `shared` must stay small: generic DTO helpers, errors, event bus/job runner, and no business rules.

Internal communication:

- Replace local HTTP calls with internal ports:
  - `PredictionPort.predict_batch(...)`
  - `StaticAnalysisPort.start_scan/get_scan/cancel_scan(...)`
  - `RiskAssessmentPort.assess(...)`
  - `TextAnalysisPort.analyze_document(...)`
  - `RepositoryProvider.list_repos/list_branches/clone(...)`
- Use DTOs/contracts for module input/output.
- Use an in-process job runner first for metrics and scans; keep the interface compatible with a future worker.
- Use domain events only for cross-module notifications such as `ProjectCreated`, `MetricsExtracted`, `ScanRiskReady`.

What remains external:

- PostgreSQL.
- GitHub API and git clone/fetch.
- CodeQL CLI/tooling as an external executable dependency, not an HTTP microservice.
- LLM/text-analysis providers.
- SMTP/email provider.
- Model artifact files mounted into the backend image/container.
- Frontend, because no frontend source exists in this backend repo.

## 3. Migration Strategy

Step 0: Baseline and protect contracts.

- Export current OpenAPI and keep the Postman collection as compatibility reference.
- Add smoke checks for `/health`, auth, project CRUD, metrics status, prediction, SCA scan polling, risk assessment, diagram validation, and requirements analysis.
- Do not rename folders or remove containers yet.

Step 1: Introduce internal contracts without changing behavior.

- Add public contract modules for prediction, static analysis, risk, repository access, and textual analysis.
- Keep existing HTTP clients as adapter implementations behind those contracts.
- Move orchestration out of `project` routes into application services while preserving public URLs.

Rollback: switch contracts back to legacy HTTP adapters.

Step 2: Fold stateless/pure modules first.

- Integrate `fl`, `diagram_validation`, and `requirements_analysis` into the root API process.
- Preserve `/api/v1/fl/*`, `/api/v1/diagram-validation/*`, and expose `/api/v1/requirements/*` from the root app.
- Keep legacy containers available behind a compose profile until frontend/API smoke tests pass.

Rollback: re-enable proxy/legacy containers.

Step 3: Fold prediction.

- Load the existing model bundle during root app lifespan.
- Keep `/api/v1/ml/predict` and `/api/v1/ml/model/info`.
- Change project prediction/risk orchestration to call `PredictionPort` directly.
- Keep model path, model volume, and degraded-mode behavior.

Rollback: use the legacy ML HTTP adapter.

Step 4: Move SCA persistence safely.

- Add root Alembic migration for `scan_analyses` matching the current SCA table.
- Stop SCA startup schema mutation after migration exists.
- Copy existing SCA data from `sca-db` to the main DB if scan history must be preserved.
- Keep old `sca-db` volume untouched until verification completes.

Rollback: point `StaticAnalysisPort` back to legacy SCA service and old DB.

Step 5: Fold SCA execution.

- Move SCA router/logic into the root app behind `StaticAnalysisPort`.
- Pass GitHub access through an internal token provider instead of `X-GitHub-Token`.
- Keep scan IDs, statuses, fuzzy inputs, issue response shapes, and polling semantics unchanged.
- Keep CodeQL cache directories and memory limits as environment-driven settings.

Rollback: legacy SCA service remains available through adapter/compose profile.

Step 6: Normalize structure and cleanup.

- Rename only after behavior is stable; use compatibility re-exports during transition.
- Remove reverse proxies and service URLs after all internal adapters are active.
- Delete redundant service Dockerfiles/compose files only after the default compose is stable.
- Update README and environment examples last.

## 4. Database Plan

Current schema:

- Main Alembic migration owns auth/project/metrics tables.
- SCA table `scan_analyses` exists only in `sca-db` and is managed by `create_all` plus manual `ALTER TABLE`.
- No schema currently exists for ML, FL, diagram validation, or requirements analysis.

Target plan:

- Use one SQLAlchemy engine/session and one Alembic migration stream.
- Keep existing table names and columns for main DB tables.
- Add `scan_analyses` to the main migration set without renaming it.
- Do not add new foreign keys from SCA to projects/users in the first migration; preserve nullable `project_id`/`user_id` compatibility.
- Prefer data copy over destructive migration; keep old SCA DB as rollback backup.
- Do not persist prediction, risk, requirements, diagram, dashboard, or report outputs until a concrete feature requires it.

## 5. Docker and Environment Plan

Target development compose:

- `api`: one backend container on `8000`.
- `db`: PostgreSQL only.
- Volumes: `postgres_data`, `repos_data`, `profile_pictures_data`, `model_data` or model bind mount, `sca_cache_data`.
- Optional profiles during migration: `legacy-ml`, `legacy-fl`, `legacy-sca`, `legacy-requirements`.
- Do not expose internal legacy ports except when those profiles are explicitly used.
- Keep frontend as an external app configured through `FRONTEND_URL` and `BACKEND_CORS_ORIGINS`.

Target backend image:

- Use one Python version compatible with all current dependencies.
- Install unified dependencies from grouped requirement files.
- Include CodeQL CLI and query packs only in the backend image variant that runs SCA.
- Mount model artifacts and SCA caches; do not bake secrets or model files into the image.
- Run Alembic on startup or as a separate migration command, but not both in production.

Environment cleanup:

- One root `.env.example`.
- Ignore real `.env` files.
- Remove service-level `.env` files from required runtime once the modules are internal.
- Keep all ports, paths, model locations, DB settings, CORS, GitHub, email, LLM, and CodeQL settings configurable.

## 6. Communication and Coupling Rules

- Controllers only validate request/response and call application services.
- Application services orchestrate use cases but do not perform raw SQL or external HTTP directly.
- Repositories are private to their owning module.
- Cross-module calls use contracts/DTOs only.
- External systems are adapters behind ports.
- No circular imports.
- No module reaches into another module’s SQLAlchemy models.
- No business logic in `app.core`, Docker files, config classes, or route handlers.
- `shared` cannot contain project/auth/SCA/prediction-specific logic.
- Long-running jobs must store durable status before work begins.

## 7. Testing and Safety Plan

Existing tests:

- SCA tests cover cache behavior, fuzzy input shaping, FL input compatibility, and CodeQL command safety.
- Diagram tests cover parsers and validators across PlantUML, Mermaid, and XMI.
- Auth/project/API contract tests are currently missing or empty.

Required before migration:

- API contract tests for existing public routes.
- Auth tests for signup/login/refresh/logout/me/GitHub-connect error handling.
- Project tests for CRUD, branch validation, metrics status, prediction preconditions, analyze, and risk-assess.
- Module unit tests for prediction, risk, requirements extraction/analysis, repository adapter, and metrics extraction boundaries.
- DB migration tests for upgrade/downgrade and SCA data import.
- Docker smoke tests for `api + db`, model missing/degraded mode, CodeQL cache volume, and health checks.
- Compatibility tests proving old frontend URLs still work.

After each step checklist:

- Run unit tests for touched modules.
- Run API contract smoke tests.
- Start compose from clean volumes and existing volumes.
- Verify Alembic upgrade.
- Create a project, extract metrics, run prediction, start SCA, poll scan, run risk assessment.
- Verify no frontend route or response shape changed.

## 8. Final Deliverables

Roadmap:

- Baseline contracts and tests.
- Internal contracts/adapters.
- Fold FL/diagram/requirements.
- Fold prediction.
- Migrate SCA DB.
- Fold SCA execution.
- Simplify Docker/env.
- Remove legacy HTTP proxies and stale files.

Architecture map:

```text
Client/Frontend
  -> FastAPI API layer
    -> Auth
    -> Projects
    -> Metrics
    -> Prediction
    -> Static Analysis
    -> Risk Assessment
    -> Requirements Analysis
    -> Diagram Analysis
    -> Dashboard/Reports/Admin
      -> PostgreSQL
      -> External adapters: GitHub, Git, CodeQL CLI, LLM provider, SMTP, model files, file storage
```

Do not change yet:

- Public API URLs and response shapes.
- Existing database table names.
- Stored user/project/file metric data.
- SCA scan response format and status values.
- Model artifact format/path semantics.
- GitHub OAuth redirect behavior.
- Frontend integration assumptions.
- SCA container/DB until fallback is verified.

Highest risks and mitigations:

- SCA migration risk: keep legacy service and DB until scan parity passes.
- Prediction dependency risk: migrate behind a feature flag and keep legacy HTTP adapter.
- Frontend breakage risk: contract tests from current OpenAPI/Postman before moving routes.
- Secret leakage risk: move to `.env.example` and ignore real `.env` files.
- Background task reliability risk: introduce a job-runner interface before changing execution.

Assumptions:

- The preferred target is one public backend API container where feasible.
- SCA may remain temporarily as a legacy fallback during migration because of CodeQL runtime size and memory use, but the target communication path is internal, not HTTP.
- Frontend code is outside this backend repository, so Docker should support it through CORS and URLs rather than inventing a frontend container here.
