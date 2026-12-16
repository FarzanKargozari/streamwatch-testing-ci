# StreamWatch

**A tested, containerized FastAPI service that watches camera network health and raises an alarm when packet loss gets too high.**

[![CI](https://github.com/FarzanKargozari/streamwatch-testing-ci/actions/workflows/tests.yml/badge.svg)](https://github.com/FarzanKargozari/streamwatch-testing-ci/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.14-blue)
![Tests](https://img.shields.io/badge/tests-42%20passing-brightgreen)
![Crash test](https://img.shields.io/badge/crash%20test-0%20readings%20lost-brightgreen)
![Coverage](https://img.shields.io/badge/coverage-100%25-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Ruff](https://img.shields.io/badge/lint-ruff-261230)](https://github.com/astral-sh/ruff)

![Live alarm dashboard, recorded on the hosted demo: cameras turn red when packet loss reaches 2%](docs/images/dashboard.gif)

**Live dashboard:** https://streamwatch-testing-ci.onrender.com/dashboard ·
**API docs:** https://streamwatch-testing-ci.onrender.com/docs
(free hosting, so the first request can take up to a minute while the service wakes up)

---

## What it does

- **Collects telemetry:** cameras send packet loss (%) and latency (ms) to a REST API.
- **Raises alarms:** any reading with packet loss of **2% or more** is flagged and logged.
- **Reports health:** clients can ask for the latest reading and alarm state of any camera.
- **Shows it live:** a dashboard at `/dashboard` turns a camera red the moment its packet loss reaches 2%, with a trend line and an alarm log.
- **Keeps data through crashes:** readings can be stored in a SQLite file or PostgreSQL. A crash test kills the API under load and proves no accepted reading is lost.
- **Ships safely:** linting, 42 automated tests, a Docker build check and the crash test run in CI on every push; Locust covers load testing.

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        C1[Camera 1]
        C2[Camera 2]
        C3[Camera N]
        L[Locust load test]
    end

    subgraph Container["Docker container (python:3.12-slim, non-root)"]
        API["FastAPI app<br/>(Uvicorn)"]
        V{{"Pydantic validation<br/>+ API key check"}}
        DB[("SQLite (memory or file)<br/>or PostgreSQL")]
        A["Alarm check<br/>loss ≥ 2%"]
    end

    C1 & C2 & C3 & L -- "POST /telemetry<br/>GET /health" --> API
    API --> V --> DB
    V --> A
```

**CI/CD flow:**

```mermaid
flowchart LR
    Dev[git push / pull request] --> Lint["Lint<br/>ruff + black"]
    Lint --> Test["Tests<br/>pytest on Python 3.12 and 3.14<br/>+ coverage"]
    Test --> Docker["Docker build<br/>+ container smoke check"]
    Docker --> Crash["Crash test<br/>kill under load:<br/>SQLite and PostgreSQL"]
    Test --> Reports[(JUnit + coverage<br/>artifacts)]
    Dev -. "main branch" .-> Render["Render<br/>builds Dockerfile and deploys"]
```

**Design choices (short):**

- `create_app()` is an **app factory**: each call builds a new app with its own database. Every test gets a clean app, so tests never affect each other.
- Storage is picked with **`STREAMWATCH_DB`**: in-memory SQLite (default), a SQLite file, or PostgreSQL. One connection is shared between request threads, so a **`threading.Lock`** protects every read and write (see the [case study](#engineering-case-study-sqlite-concurrency-bug)).
- A reading is only reported as accepted **after it is committed**, so a crash can never lose data the client was told is saved.
- **Pydantic** rejects bad input (for example negative latency or packet loss above 100%) with HTTP 422 before it reaches the database.

## Quick start

### Run locally

```bash
git clone https://github.com/FarzanKargozari/streamwatch-testing-ci.git
cd streamwatch-testing-ci

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

uvicorn streamwatch:create_app --factory --reload --port 8000
```

Open http://localhost:8000/dashboard for the live dashboard, or http://localhost:8000/docs for the interactive Swagger UI.

### See the dashboard come alive

In a second terminal, send realistic telemetry for six cameras. Now and then a camera has a "bad patch" with high packet loss, so you can watch alarms appear and clear:

```bash
python scripts/simulate_cameras.py            # Ctrl+C to stop
```

![Dashboard with three cameras in alarm](docs/images/dashboard.png)

The page is one HTML file ([`static/dashboard.html`](static/dashboard.html)) with no build step and no frameworks. Every second it reads `GET /api/streams` and each camera's `/history`, then updates the cards, the trend lines and the alarm log. Camera names are inserted as text, never as HTML, so a stream id cannot inject code into the page.

### Run with Docker

```bash
docker build -t streamwatch .
docker run --rm -p 8000:8000 streamwatch
```

![Docker build and run](docs/images/docker.png)

### Run with persistent storage (docker compose)

| `STREAMWATCH_DB` | Storage | Data after restart |
|---|---|---|
| not set (default) | SQLite in memory | lost |
| `/data/streamwatch.db` | SQLite file (mount a volume on `/data`) | kept |
| `postgresql://user:pass@host:5432/db` | PostgreSQL | kept |

```bash
docker compose --profile sqlite up -d --build     # SQLite file on a volume, http://localhost:8000
docker compose --profile postgres up -d --build   # PostgreSQL, http://localhost:8001
```

## API

All endpoints need the header `x-api-key: training-key`. It is a demo key only, not real authentication.

| Method | Endpoint | What it does | Success | Errors |
|---|---|---|---|---|
| `POST` | `/api/streams/{stream_id}/telemetry` | Store a reading and return whether it raised an alarm | `201` | `401` bad key, `422` invalid body |
| `GET` | `/api/streams/{stream_id}/health` | Return the latest reading and alarm state | `200` | `401` bad key, `404` unknown stream |
| `GET` | `/api/streams` | Every camera with its latest reading and reading count | `200` | `401` bad key |
| `GET` | `/api/streams/{stream_id}/history?limit=30` | Recent readings, oldest first (limit 1–200) | `200` | `401` bad key, `404` unknown stream, `422` bad limit |
| `GET` | `/api/stats` | Count stored readings and streams | `200` | `401` bad key |
| `GET` | `/dashboard` | Live alarm dashboard (`/` redirects here) | `200` | |

**Send a reading:**

```bash
curl -X POST http://localhost:8000/api/streams/camera-01/telemetry \
  -H "x-api-key: training-key" \
  -H "Content-Type: application/json" \
  -d '{"packet_loss_percent": 3, "latency_ms": 25}'
```

```json
{"stream_id": "camera-01", "alarm": true}
```

**Get the latest health:**

```bash
curl http://localhost:8000/api/streams/camera-01/health \
  -H "x-api-key: training-key"
```

```json
{"stream_id": "camera-01", "packet_loss_percent": 3.0, "latency_ms": 25.0, "alarm": true}
```

![Swagger UI](docs/images/swagger.png)

## Testing

### Unit and API tests (pytest)

42 tests, with **100% statement and branch coverage** of `streamwatch.py` and `network_client.py`. The PostgreSQL test runs when `STREAMWATCH_TEST_POSTGRES_URL` is set (CI starts a real PostgreSQL server for it).

```bash
bash run_tests.sh        # pytest + JUnit XML + coverage report
# or simply
pytest -v
```

| Area | Examples |
|---|---|
| API behavior | status codes, missing streams (404), latest reading wins, camera list and history order |
| Security | requests without a valid API key get 401 |
| Validation | negative latency, packet loss below 0 or above 100 (422) |
| Business rules | alarm boundaries at 0, 1.5, 2 and 3% packet loss |
| Data | SQLite storage, five-camera data isolation, data survives a restart (SQLite file and PostgreSQL) |
| Reliability | network timeouts and retry logic with `unittest.mock` |
| Performance | single and average response time limits |
| Concurrency | 50 parallel requests on a shared app (regression test) |

![Lint and test run](docs/images/tests.png)

### Load test (Locust)

Five simulated users send telemetry for five cameras:

```bash
# Terminal 1: start the app (locally or with Docker)
uvicorn streamwatch:create_app --factory --port 8000

# Terminal 2: run a 30-second headless load test with an HTML report
locust -f locustfile.py --headless --host http://127.0.0.1:8000 \
  --users 5 --spawn-rate 1 --run-time 30s --html locust_report.html

# Then check that every camera stored healthy data
python scripts/verify_cameras.py
```

Sample result (Docker container on a laptop, 5 users, 30 s):

| Requests | Failures | Average | Median | P95 | P99 | Throughput |
|---:|---:|---:|---:|---:|---:|---:|
| 90 | 0 | 9.4 ms | 8 ms | 23 ms | 50 ms | 3.2 req/s |

These are local numbers, not production guarantees. Throughput is low because each simulated user waits 1–2 seconds between requests.

![Locust report](docs/images/locust.png)

### Crash test: kill the API under load

[`scripts/crash_test.sh`](scripts/crash_test.sh) starts a Locust load test (20 users, 40 s), **hard-kills the API container after 15 seconds**, starts it again and checks that every reading Locust saw accepted is still in the database.

```bash
bash scripts/crash_test.sh sqlite
bash scripts/crash_test.sh postgres
```

```text
== Crash test: postgres ==
killed api-postgres while under load
accepted: 492  stored: 502  lost: 0  restart: 1.70s
PASS: no data lost, restart 1.70s (limit 10s)
```

| Storage | Accepted | Stored | Lost | Restart |
|---|---:|---:|---:|---:|
| SQLite file on a volume | 486 | 492 | **0** | 0.99 s |
| PostgreSQL 17 | 492 | 502 | **0** | 1.70 s |

"Stored" can be a little higher than "accepted": a request cut off by the kill may already have been saved. Only missing readings count as lost. Why PostgreSQL was chosen for the hosted demo: [decision record](docs/decisions/0001-persistent-storage.md).

## Code quality

- **ruff** for linting (pyflakes, pycodestyle, import order, bugbear, modern syntax, type-hint checks)
- **black** for formatting
- **Type hints and docstrings** on all application code

```bash
ruff check .
black --check .
```

Settings live in [`pyproject.toml`](pyproject.toml); shared editor settings in [`.editorconfig`](.editorconfig).

## CI/CD

### GitHub Actions ([`.github/workflows/tests.yml`](.github/workflows/tests.yml))

Runs on every push and pull request to `main`, and can be started by hand.

1. **Lint:** install ruff and black, then run `ruff check .` and `black --check .`. Tests do not run if this step fails.
2. **Test (matrix: Python 3.12 and 3.14):** start a PostgreSQL service, create a virtual environment, install `requirements-dev.txt`, and run `run_tests.sh` (pytest with JUnit XML and coverage).
3. **Upload reports:** JUnit and coverage XML files are saved as build artifacts for each Python version, even when tests fail.
4. **Docker:** build the image, start a container and wait until `/docs` responds. This catches a broken Dockerfile before deployment.
5. **Crash test (SQLite and PostgreSQL):** start the service with docker compose, kill it under load, restart it and fail the build if any accepted reading was lost.

![GitHub Actions run: lint, tests on two Python versions, Docker build](docs/images/ci.png)

### Jenkins ([`Jenkinsfile`](Jenkinsfile))

The same pipeline for teams that use Jenkins:

1. **Setup Python:** create `.venv` and install `requirements-dev.txt`.
2. **Lint:** run ruff and black.
3. **Run Automated Tests:** run `run_tests.sh`.
4. **Post:** publish JUnit test results and the Cobertura coverage report in Jenkins.

### Deployment (Render)

Render is connected to the `main` branch. On each push it builds the [`Dockerfile`](Dockerfile) and deploys the new container.

## Project structure

```text
.
├── streamwatch.py            # FastAPI app: endpoints, validation, alarms, storage
├── network_client.py         # Timeout and retry helpers
├── main.py                   # Small example function (first smoke test)
├── test_streamwatch.py       # API, data, performance and concurrency tests
├── test_storage.py           # Data survives a restart (SQLite file, PostgreSQL)
├── test_dashboard.py         # Dashboard page, camera list and history endpoints
├── static/dashboard.html     # Live alarm dashboard (plain HTML, CSS and JavaScript)
├── test_network_client.py    # Timeout and retry tests with mocks
├── test_stage_latency.py     # Processing-stage latency test
├── test_main.py              # Smoke test
├── locustfile.py             # Locust load-test scenario
├── run_tests.sh              # pytest + JUnit XML + coverage (used by CI)
├── scripts/
│   ├── crash_test.sh         # Kill the API under load, check no data is lost
│   ├── simulate_cameras.py   # Realistic telemetry for the dashboard demo
│   ├── verify_cameras.py     # Post-load-test data check
│   └── git_push.sh           # Test, then commit and push selected files
├── docs/decisions/           # Decision records (storage choice)
├── docs/images/              # README screenshots and dashboard GIF
├── docker-compose.yml        # SQLite-volume and PostgreSQL setups
├── .github/workflows/        # GitHub Actions pipeline
├── Jenkinsfile               # Jenkins pipeline
├── Dockerfile                # Production image (runtime deps only, non-root)
├── requirements.txt          # Pinned runtime dependencies
├── requirements-dev.txt      # Pinned test, lint and load-test tools
└── pyproject.toml            # ruff, black and pytest settings
```

## Engineering case study: SQLite concurrency bug

**Problem.** During concurrent HTTP testing, some requests failed with HTTP 500:

```text
sqlite3.DatabaseError: cannot start a transaction within a transaction
```

**Root cause.** Several request threads used one shared SQLite connection at the same time, so their transactions overlapped.

**Fix.** A `threading.Lock` now wraps every database read and write, so only one thread uses the connection at a time.

**Proof.** `test_concurrent_shared_api` sends 50 requests in parallel batches and checks that exactly 10 readings are stored per camera. It stays in the suite as a regression test.

## Known limitations

This is a portfolio and learning project, not a production monitoring system.

- The live demo still uses in-memory storage, so its data is lost on restart. Persistent storage is ready (see [the decision record](docs/decisions/0001-persistent-storage.md)) but not switched on for the free deployment.
- The API key is a fixed demo value.
- Render deploys on every push to `main`; it does not wait for CI to pass.
- The free Render instance sleeps when idle.

## Roadmap

- [x] Persistent storage (SQLite file or PostgreSQL) with a crash test in CI
- [x] Live alarm dashboard
- [ ] Switch the live demo to Render PostgreSQL
- [ ] Read the API key from an environment variable or secret store
- [ ] Add `/healthz` (liveness) and `/readyz` (readiness) endpoints
- [ ] Add Pydantic response models so the API docs show response shapes
- [ ] Deploy only after CI passes (Render deploy hook triggered from GitHub Actions)
- [ ] Run a post-deployment smoke test against the live URL
- [ ] Publish the Docker image to GitHub Container Registry
- [ ] Add a short Locust run to CI with a latency budget

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE) © 2026 Farzaneh Kargozari
