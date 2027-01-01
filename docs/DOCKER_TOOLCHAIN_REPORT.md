# Docker toolchain and development workflow report

Date: 2027-01-01. Measured on Windows 11 with Docker Desktop 29.10.1, 16 CPUs and 15.5 GB of memory for Docker.

## Summary

- The compilers and CodeQL now live in their own versioned image, `sca-toolchain`. The API image builds on top of it, so rebuilding the API no longer downloads them.
- Rebuilding the API image after a code change takes about 5 seconds. For everyday edits no rebuild is needed: saved changes reach the running containers in about 2 seconds (frontend) or 6 seconds (backend).
- The old Dockerfile could no longer be built from scratch. That is fixed.
- All 108 backend tests pass, and CodeQL scans work for all 7 supported languages.
- Each machine builds the toolchain image once, before the first API build.

## What was wrong

### Heavy downloads were tied to the app image

One Dockerfile installed the JDK, Maven, Go, Node, .NET, C/C++ tools, CodeQL, the Python packages and the app. Docker's build cache hid the cost until the cache was lost. A cache cleanup, a new machine or server, or an update to the unpinned `python:3.12-slim` tag downloaded everything again.

### The image could not be built from scratch

CodeQL was pinned to 2.24.2, but its query packs were not pinned. The latest packs use a format this version cannot read:

```text
Could not get manifest for codeql/java-queries@1.12.2
UnrecognizedPropertyException: Unrecognized field "digest"
```

Retrying could not fix this. Any machine without an old build cache would have failed.

### Live reload did not work on Windows

The backend already mounted `app/` and ran with `--reload`. In a test, edits made on Windows produced no file events inside the container, so nothing reloaded. The frontend had no development container.

## What changed

### Two images instead of one

| Image | Contains | Rebuild when |
|---|---|---|
| `ghcr.io/defexhunter/sca-toolchain:codeql-2.24.2-r1` (5.89 GB) | Python, compilers, CodeQL and its query packs | A compiler or CodeQL version changes |
| `defexhunter-backend-api` (7.86 GB, including the toolchain layers) | Python packages and app code | `requirements.txt` changes, or to refresh the code baked into the image |

Details of the toolchain image (`docker/sca-toolchain/Dockerfile`):

- **Official CodeQL bundle:** the CLI and the query packs released with it come in one download, so their versions always match. Its SHA-256 checksum is verified.
- **Pinned base image:** Python is pinned by digest, so an upstream update cannot invalidate the layers.
- **Unreliable networks:** downloads retry, and the CodeQL download resumes where it stopped. Tools are installed in separate layers, so one failure does not discard the others.

Cache mounts (`RUN --mount=type=cache`) were deliberately not used. Commit `f98a68f` added them and `cb3a967` removed them during deployment work, and they would not help on a new machine anyway.

### Files

| File | Change |
|---|---|
| `docker/sca-toolchain/Dockerfile` | New toolchain image |
| `Dockerfile` | Starts from the toolchain; installs Python packages, then copies the code |
| `docker-compose.yml` | Adds the build-only `sca-toolchain` service and a configurable `API_PORT` |
| `docker-compose.override.yml` | Detects file changes by polling once per second |
| `DefexHunter-Frontend/docker-compose.yml` | New development container with hot reload |
| `app/modules/defect_prediction/predictor.py` | Fixes the local model's feature order |
| `tests/defect_prediction/test_predictor.py` | Adds two regression tests for the local model |
| `README.md`, `.env.example` | Document the toolchain build and `API_PORT` |

### Local prediction fix

When the ML service cannot be reached, the backend uses `model/random_forest.pkl`. It passed the features in a different order from the one used in training. For the same input it gave a defect probability of 0.399 instead of 0.460. It now uses the column order stored in the model and matches the hosted service. If a model needs a feature the backend does not collect, the result is marked `fallback_error` instead of being scored with zeros.

## Results

| Check | Result |
|---|---|
| First toolchain build, with downloads | 721 s, once per toolchain version |
| API image build, installing Python packages | 374 s |
| API image rebuild after a code change | 4.8 s |
| Toolchain used with no build cache and no network | Works, 5.1 s |
| Backend edit live in the running container | 5.9 s |
| Frontend edit live in the running container | 1.6–2.0 s (4.1 s for the first edit) |
| Backend CPU while idle | 2.6–4.2% (about 72% before tuning the polling interval) |
| Backend tests | 108 passed |

Download times depend on the network, which was slow and unstable during this work. There is no "before" build time, because the old Dockerfile failed to build.

CodeQL was run on a small sample per language, using the app's own build and analysis commands:

| Language | Build method that worked | Issues found |
|---|---|---|
| Python | none needed | 2 |
| JavaScript/TypeScript | none needed | 3 |
| Ruby | none needed | 2 |
| Go | `go build` | 1 |
| Java | `mvn package` | 5 |
| C# | `dotnet build` | 3 |
| C/C++ | CodeQL autobuild | 3 |

Not tested: a full scan started from the website (this needs GitHub sign-in), and AI explanations of scan results.

## Daily workflow

First time on a machine:

```bash
# In DefexHunter-Backend, after creating .env from .env.example
docker compose build sca-toolchain
docker compose up -d --build db api

# In DefexHunter-Frontend
docker compose up -d
```

After that:

| You change | What to do |
|---|---|
| Frontend or backend code | Save the file |
| `package.json` | `npm install`, then `docker compose restart web` |
| `requirements.txt` | `docker compose up -d --build api` |
| Add a migration | `docker compose restart api` |
| `.env` | `docker compose up -d api` |
| Compiler or CodeQL version | Follow the steps below |

Saving a backend file restarts the API process, which stops any running scan. Avoid editing backend code while testing a scan.

### Updating the toolchain

1. Edit `docker/sca-toolchain/Dockerfile`. For a new CodeQL version, change both `CODEQL_VERSION` and `CODEQL_BUNDLE_SHA256`; the checksum is on the `codeql-action` release page.
2. Choose a new tag, such as `codeql-2.25.0-r1`, and set it in `Dockerfile` and at the top of `docker-compose.yml`.
3. Run `docker compose build sca-toolchain`, then `docker compose up -d --build api`.

## Sharing the toolchain image

The image is not published, so each machine builds it once. Without it, the API build fails with a `403 Forbidden` error from `ghcr.io`. Publishing it to GitHub Container Registry would let teammates download it instead of building it.

The query packs changed with this update, so the first scan of each commit will be recomputed instead of using older cached results.

## Remaining issues

- **C/C++ builds:** the app runs `make -j$(nproc)`, but CodeQL does not expand `$(nproc)`, so the command fails and CodeQL's automatic build is used instead. The CMake command has the same problem. This is an older bug in `app/modules/scans/pipeline.py`.
- **scikit-learn versions:** the model was trained with 1.8.0 and the backend uses 1.6.1. It loads with a warning and gave the same result for the input tested, but the versions should be aligned.
- **AI explanations:** `OLLAMA_BASE_URL` is `http://localhost:11434`, which inside the container means the container itself. To use Ollama on the host, set it to `http://host.docker.internal:11434`.
- **Image size:** scans run inside the API process, so the API image must include every compiler. Moving scans to a separate worker container would make the API image much smaller and stop code reloads from interrupting scans. That is a larger change to the application.
