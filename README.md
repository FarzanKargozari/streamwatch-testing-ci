# StreamWatch

**Watches the health of real Ontario highway cameras: a tested FastAPI service, a data pipeline to Snowflake, and live dashboards.**

[![CI](https://github.com/FarzanKargozari/streamwatch-testing-ci/actions/workflows/tests.yml/badge.svg)](https://github.com/FarzanKargozari/streamwatch-testing-ci/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)

![Live dashboard with real Ontario 511 traffic cameras](docs/images/real-cameras.png)

**Live dashboard:** https://streamwatch-testing-ci.onrender.com/dashboard ·
**API docs:** https://streamwatch-testing-ci.onrender.com/docs
(free hosting, so the first request can take up to a minute while the service wakes up)

The hosted dashboard watches **24 real traffic cameras** in Ontario, see [Real cameras](#real-cameras).

---

## Testing at a glance

Every number below is enforced by CI on every push, so the green CI badge means it is still true.

| What | How | Gate in CI |
|---|---|---|
| **177 automated tests** | Unit, API, validation, auth, concurrency, storage, simulator, demo mode, real cameras, browser | All must pass; everything except the browser tests runs on both Python 3.12 and 3.14 |
| **Coverage** | Branch coverage of the app and the simulator | Build fails below **95%** |
| **Property-based tests** | Hypothesis: ~800 generated inputs per run | No failing example |
| **Contract tests** | Schemathesis checks every endpoint against the OpenAPI spec | No undocumented status code, no schema mismatch, no 5xx |
| **4 browser tests** | Part of the 177: Playwright drives the dashboard in Chromium, including an XSS check | All must pass |
| **Load test** | Locust, 20 users for 60 s, writers and readers | p95 ≤ 200 ms and 0% errors |
| **Crash test** | Kill the API under load, restart, count readings | 0 accepted readings lost |
| **Security** | pip-audit, Trivy image scan, Dependabot | No known or critical fixable vulnerabilities |

**6 defects found and fixed, each with a regression test.** The most serious: sending `NaN` crashed the API with HTTP 500, and `Infinity` was stored and later returned as `null`. All the details are in the [test plan](TEST_PLAN.md#5-defects-found), along with risks, requirement-to-test traceability and the exit criteria.

## What it does

- **Collects telemetry:** cameras send packet loss (%) and latency (ms) to a REST API.
- **Raises alarms:** any reading with packet loss of **2% or more** is flagged and logged.
- **Reports health:** clients can ask for the latest reading and alarm state of any camera.
- **Shows it live:** a dashboard at `/dashboard` turns a camera red the moment its packet loss reaches 2%, with a trend line and an alarm log.
- **Keeps data through crashes:** readings can be stored in a SQLite file or PostgreSQL. A crash test kills the API under load and proves no accepted reading is lost.
- **Ships safely:** linting, 177 tests (4 of them in a browser), a load test with pass/fail limits, security scans and the crash test all run in CI on every push.

## Architecture

Every 5 minutes the service asks each camera for a picture and stores the result in PostgreSQL. The live dashboard reads from the service. Twice a day, Dagster copies the new readings to Snowflake, where Streamlit shows the summary. Grafana Cloud collects the metrics of the live service and shows them on a dashboard.

```mermaid
flowchart LR
    CAM["24 Ontario 511<br/>highway cameras"] -->|picture check<br/>every 5 minutes| API

    subgraph Render["Render (Docker container)"]
        API["FastAPI service<br/>validation, API key,<br/>alarm at 2%"]
    end

    API <--> DB[("PostgreSQL")]
    API --> LIVE["Live dashboard"]
    API -->|/metrics| PROM["Prometheus"]
    PROM --> GRAF["Grafana"]
    DB -->|twice a day| DAG["Dagster pipeline<br/>with data checks"]

    subgraph Snowflake
        SNOW[("Camera readings<br/>and hourly summary")] --> ST["Streamlit dashboard"]
    end

    DAG --> SNOW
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
- Storage is picked with **`STREAMWATCH_DB`**: a SQLite file (default), PostgreSQL, or in-memory SQLite for tests. One connection is shared between request threads, so a **`threading.Lock`** protects every read and write (see the [case study](#engineering-case-study-sqlite-concurrency-bug)).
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

![Simulated cameras turn red when packet loss reaches 2%](docs/images/dashboard.gif)

The page is one HTML file ([`static/dashboard.html`](static/dashboard.html)) with no build step and no frameworks. Every second it reads `GET /api/streams` and each camera's `/history`, then updates the cards, the trend lines and the alarm log. Camera names are inserted as text, never as HTML, so a stream id cannot inject code into the page.

### Run with Docker

```bash
docker build -t streamwatch .
docker run -d --name streamwatch -p 8000:8000 -v streamwatch-data:/data streamwatch
```

Readings are saved on the `streamwatch-data` volume, so they survive `docker kill`, a restart, and even removing the container.

![Docker build and run](docs/images/docker.png)

### Run with persistent storage (docker compose)

| `STREAMWATCH_DB` | Storage | Data after restart |
|---|---|---|
| not set (default) | SQLite file `streamwatch.db` (in Docker: `/data/streamwatch.db`) | kept |
| `/data/streamwatch.db` | SQLite file (mount a volume on `/data`) | kept |
| `postgresql://user:pass@host:5432/db` | PostgreSQL | kept |
| `:memory:` | SQLite in memory (used by the tests) | lost |

Set **`STREAMWATCH_DEMO_CAMERAS=6`** to turn on demo mode: the service writes simulated readings for 6 cameras every second and keeps only the newest 7,200 (2 hours) per camera. It is off by default and useful for trying the service without real cameras.

```bash
docker compose --profile sqlite up -d --build     # SQLite file on a volume, http://localhost:8000
docker compose --profile postgres up -d --build   # PostgreSQL, http://localhost:8001
```

### Real cameras

With a free [Ontario 511](https://511on.ca/developers/doc) developer key in **`ONTARIO_511_KEY`**, the service checks 24 real highway cameras instead of simulated ones ([`ontario.py`](ontario.py)). Every camera is asked for its picture every 5 minutes, which stays well under the 10 requests per minute the site allows. The service records:

- **Failed checks:** the share of checks in the last half hour without a picture. It is stored in the packet loss field, but it is not network packet loss: that cannot be measured from a web picture.
- **Response time:** how long the picture took.
- **Stuck pictures:** a camera can answer quickly and still show an old picture. The `Last-Modified` header does not help: in a manual check, some pictures did not change for 4 minutes while the header said they were seconds old. So the service compares the pictures themselves, and the dashboard marks a camera as stuck after an hour without a change.

Pictures are only compared, never stored. The cameras are chosen by a hash of their id, so they are spread over the province and stay the same after a restart. Data: Ontario 511, [Open Government Licence – Ontario](https://www.ontario.ca/page/open-government-licence-ontario).

### Monitor it with Grafana

Grafana Cloud reads `/metrics` from the live service and shows the 24 Ontario highway cameras: failed checks, response time, stuck pictures and the slowest cameras. The dashboard is saved in [`real-cameras.json`](monitoring/grafana/cloud/real-cameras.json).

![Grafana Cloud dashboard with 24 Ontario highway cameras](docs/images/grafana.png)

To run the monitoring on your own computer:

```bash
docker compose --profile monitoring up -d --build   # then open http://localhost:3001
```

This starts StreamWatch with 24 simulated cameras, Prometheus and Grafana. The API publishes its numbers on `/metrics` (it needs the API key, as `x-api-key` or as a bearer token), Prometheus collects them every 5 seconds, and Grafana opens straight on the [camera dashboard](monitoring/grafana/dashboards/cameras.json). There are [alerts](monitoring/alerts.yml) for high packet loss, a camera that stops sending, a stuck picture, and the service being down. They are shown on the dashboard; no messages are sent.

## API

All data endpoints need the header `x-api-key`. The key comes from the `STREAMWATCH_API_KEY` environment variable; the default is the demo key `training-key`. This is demo authentication only. Every error reply (400, 401, 404, 422) is listed in the OpenAPI spec at `/docs`.

| Method | Endpoint | What it does | Success | Errors |
|---|---|---|---|---|
| `POST` | `/api/streams/{stream_id}/telemetry` | Store a reading and return whether it raised an alarm | `201` | `400` unreadable body, `401` bad key, `422` invalid values (out of range, wrong type, NaN, Infinity) |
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

The full strategy is in **[TEST_PLAN.md](TEST_PLAN.md)**: scope, risks, test levels, requirement-to-test traceability, the defect log and the exit criteria.

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium   # once, for the browser tests

bash run_tests.sh      # 143 tests + JUnit XML + coverage (fails below 95%)
pytest -m e2e          # 4 Playwright browser tests (start their own server)
```

| File | What it checks | Techniques |
|---|---|---|
| [`tests/test_api.py`](tests/test_api.py) | Every endpoint does what the API table says | Functional, data isolation |
| [`tests/test_alarms.py`](tests/test_alarms.py) | The 2% alarm rule and alarm logging | Boundary values (1.99 / 2 / 2.000001) |
| [`tests/test_validation.py`](tests/test_validation.py) | Bad input gets a clear 4xx, never a 500 | Equivalence classes, boundaries, negative tests |
| [`tests/test_auth.py`](tests/test_auth.py) | Missing, wrong and near-miss keys on every endpoint | Negative tests, configuration |
| [`tests/test_properties.py`](tests/test_properties.py) | Round-trips, alarm rule, "never a 5xx" for any JSON | Property-based testing, fuzzing |
| [`tests/test_contract.py`](tests/test_contract.py) | Responses match the OpenAPI spec | Contract testing |
| [`tests/test_concurrency.py`](tests/test_concurrency.py) | 100 parallel writes, mixed reads and writes | Regression test for defect D1 |
| [`tests/test_storage.py`](tests/test_storage.py) | Data survives a restart (SQLite file, PostgreSQL) | Integration with real databases |
| [`tests/test_simulator.py`](tests/test_simulator.py) | Retry logic and realistic readings of the demo script | Mocks, seeded randomness |
| [`tests/test_ontario.py`](tests/test_ontario.py) | Real cameras: choice, failed checks, stuck pictures, retries, the key is never logged | Fake Ontario 511 site and clock |
| [`tests/test_demo.py`](tests/test_demo.py) | Demo mode: off by default, fills and labels the dashboard, prunes old readings, survives errors, matches the simulator script | Real app with a background thread, fakes |
| [`tests/e2e/`](tests/e2e/test_dashboard_e2e.py) | A camera turns red at 2% and recovers; names cannot inject HTML | End-to-end in a real browser |

This is what the browser test sees: packet loss reaches 2% and the camera turns red, then it recovers (slowed down).

![Recording of the Playwright test: a camera goes from OK to ALARM and back](docs/images/playwright.gif)

**Do the tests really catch bugs?** To check the browser tests, I broke the dashboard on purpose in two ways. First, it used `innerHTML` for camera names. Second, the alarm used `> 2` instead of `>= 2`. Both browser tests failed as they should, and then the code was put back. A test that never fails proves nothing.

![Lint and test run](docs/images/tests.png)

### Load test with pass/fail limits (Locust)

Camera users send telemetry while viewer users read the stream list and health, three writers for every reader. The run **fails** if p95 latency or the error rate goes over its limit, so performance is a CI gate, not a screenshot.

```bash
uvicorn streamwatch:create_app --factory --port 8000      # terminal 1

locust -f locustfile.py --headless -H http://127.0.0.1:8000 \
  -u 20 -r 5 -t 60s --max-p95-ms 200 --max-fail-ratio 0   # terminal 2
```

```text
SLO passed: 780 requests, 0 failures, p95 11 ms, 13.1 req/s
```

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

```mermaid
flowchart LR
    Lint[Lint] --> Test["Tests<br/>Py 3.12 + 3.14<br/>+ PostgreSQL"]
    Lint --> E2E[Browser tests]
    Lint --> Audit[pip-audit]
    Test --> Docker["Docker build<br/>+ Trivy scan"]
    Test --> Load["Load test<br/>p95 + error limits"]
    Docker --> Crash["Crash test<br/>SQLite + PostgreSQL"]
```

1. **Lint:** `ruff check .` and `black --check .`. Nothing else runs if this fails.
2. **Tests (Python 3.12 and 3.14):** a PostgreSQL service is started; `run_tests.sh` runs 143 tests with coverage and fails below 95%. JUnit and coverage XML are saved as artifacts.
3. **Browser tests:** Playwright installs Chromium and runs the dashboard tests. Traces are uploaded if a test fails, so the failure can be replayed step by step.
4. **Dependency audit:** pip-audit checks every pinned package for known vulnerabilities.
5. **Docker:** build the image, start it, wait for `/docs`, then scan the image with Trivy (fails on fixable critical vulnerabilities).
6. **Load test:** Locust runs for 60 s with 20 users and fails the build if p95 > 200 ms or any request fails. The HTML report is saved.
7. **Crash test (SQLite and PostgreSQL):** kill the service under load, restart it, fail if any accepted reading was lost.

Dependabot opens weekly pull requests for Python packages, GitHub Actions and the Docker base image, and each one goes through the whole pipeline.

![GitHub Actions run](docs/images/ci.png)

### Jenkins ([`Jenkinsfile`](Jenkinsfile))

An equivalent pipeline for teams that use Jenkins. It is not connected to a Jenkins server in this repository; GitHub Actions is the pipeline of record.

1. **Setup Python:** create `.venv` and install `requirements-dev.txt`.
2. **Lint:** run ruff and black.
3. **Run Automated Tests:** run `run_tests.sh`.
4. **Post:** publish JUnit test results and the Cobertura coverage report in Jenkins.

### Deployment (Render)

Render is connected to the `main` branch. On each push it builds the [`Dockerfile`](Dockerfile) and deploys the new container.

### Data pipeline (Dagster and Snowflake)

```mermaid
flowchart LR
    A[(PostgreSQL<br/>readings)] -->|new readings only| B[raw_readings]
    B --> C{checks:<br/>unique, in range}
    C -->|pass| D[camera_health_hourly]
    subgraph Snowflake
    B
    D
    end
```

[`pipeline/`](pipeline/) has two Dagster assets. `raw_readings` copies readings newer than the last loaded id, so a repeated run never loads data twice. `camera_health_hourly` has packet loss, latency and alarm share per camera and hour. If a data check fails, the summary is not updated. [`pipeline.yml`](.github/workflows/pipeline.yml) tests it against a real PostgreSQL and runs it twice a day, which keeps Snowflake credits low.

Run it locally without Snowflake (it uses a DuckDB file instead):

```bash
cd pipeline
pip install -r requirements.txt
export SOURCE_DATABASE_URL=postgresql://streamwatch:streamwatch@localhost:5432/streamwatch
dagster dev            # http://localhost:3000
```

To save credits, a run is skipped when there are no new readings, the X-Small warehouse is stopped right after each run, and a resource monitor caps it at 10 credits a month.

To connect Snowflake, run [`snowflake_setup.sql`](pipeline/snowflake_setup.sql), add the repository secrets `SNOWFLAKE_ACCOUNT` and `SNOWFLAKE_PRIVATE_KEY`, and set the repository variable `PIPELINE_ENABLED` to `true`. The database address is the same secret as for the backup, `BACKUP_DATABASE_URL`.

A small [Streamlit dashboard](pipeline/dashboard/streamlit_app.py) shows the summary of the real cameras. Simulated ones are left out. It runs inside Snowflake, which reads the code from this repository ([`snowflake_dashboard.sql`](pipeline/snowflake_dashboard.sql)). It uses the same X-Small warehouse as the pipeline and goes to sleep after 5 minutes without visitors.

![Camera health dashboard in Snowflake](docs/images/snowflake-dashboard.png)

To open it locally on the DuckDB file, run `streamlit run dashboard/streamlit_app.py` in `pipeline/`.

### Database backup

Render deletes a free PostgreSQL database about 30 days after it is created (plus a 14-day grace period). [`backup.yml`](.github/workflows/backup.yml) runs every day: it dumps the hosted database, **restores the dump into a throwaway database to prove it works**, and keeps it as a workflow artifact for 90 days. It needs the repository secret `BACKUP_DATABASE_URL` (Render's External Database URL).

To move to a new database, download the latest artifact and run:

```bash
pg_restore --no-owner --no-privileges -d "$NEW_DATABASE_URL" streamwatch.dump
```

This repository is public, so anyone signed in to GitHub can download the artifacts. That is fine here: the readings only describe public or simulated cameras. GitHub also pauses scheduled workflows after 60 days without repository activity.

## Project structure

```text
.
├── streamwatch.py              # FastAPI app: endpoints, validation, alarms, storage
├── ontario.py                  # Health checks of real Ontario 511 traffic cameras
├── static/dashboard.html       # Live alarm dashboard (plain HTML, CSS and JavaScript)
├── tests/
│   ├── conftest.py             # Shared fixtures: fresh app per test, post() helper
│   ├── test_api.py             # Functional tests for every endpoint
│   ├── test_alarms.py          # Alarm rule: boundary values, logging
│   ├── test_validation.py      # Bad input: ranges, types, NaN/Infinity, odd ids
│   ├── test_auth.py            # API key on every endpoint
│   ├── test_properties.py      # Hypothesis property-based tests
│   ├── test_contract.py        # Schemathesis OpenAPI contract tests
│   ├── test_concurrency.py     # Parallel requests (regression for D1)
│   ├── test_storage.py         # Restart with SQLite file and PostgreSQL
│   ├── test_ontario.py         # Real cameras, against a fake Ontario 511 site
│   ├── test_simulator.py       # Demo script: retries, readings
│   └── e2e/                    # Playwright browser tests for the dashboard
├── locustfile.py               # Load test with pass/fail limits
├── run_tests.sh                # pytest + JUnit XML + coverage (used by CI)
├── pipeline/                   # Dagster pipeline: PostgreSQL to Snowflake, and Streamlit dashboard
├── monitoring/                 # Prometheus, alert rules and Grafana dashboard
├── scripts/
│   ├── backup_db.sh            # Dump PostgreSQL and test the restore
│   ├── check_monitoring.sh     # Start Prometheus and Grafana, check they get data
│   ├── crash_test.sh           # Kill the API under load, check no data is lost
│   ├── grafana_screenshot.py   # Picture of the Grafana dashboard
│   ├── simulate_cameras.py     # Realistic telemetry for the dashboard demo
│   └── verify_cameras.py       # Post-load-test data check
├── TEST_PLAN.md                # Strategy, risks, traceability, defect log
├── docs/decisions/             # Decision records (storage choice)
├── docs/images/                # README screenshots and dashboard GIF
├── docker-compose.yml          # SQLite-volume and PostgreSQL setups
├── .github/                    # CI pipeline, Dependabot, PR template
├── Jenkinsfile                 # Equivalent Jenkins pipeline
├── Dockerfile                  # Production image (runtime deps only, non-root)
├── requirements.txt            # Pinned runtime dependencies
├── requirements-dev.txt        # Pinned test, lint, load-test and security tools
└── pyproject.toml              # ruff, black, pytest and coverage settings
```

## Engineering case study: SQLite concurrency bug

**Problem.** During concurrent HTTP testing, some requests failed with HTTP 500:

```text
sqlite3.DatabaseError: cannot start a transaction within a transaction
```

**Root cause.** Several request threads used one shared SQLite connection at the same time, so their transactions overlapped.

**Fix.** A `threading.Lock` now wraps every database read and write, so only one thread uses the connection at a time.

**Proof.** [`tests/test_concurrency.py`](tests/test_concurrency.py) sends 100 writes in parallel batches, plus mixed parallel reads and writes, and checks through the API that every reading was stored. It stays in the suite as a regression test (defect D1 in the [test plan](TEST_PLAN.md#5-defects-found)).

## Known limitations

This is a portfolio and learning project, not a production monitoring system.

- The live demo stores its readings in a free Render PostgreSQL database, so they survive a restart. Free databases expire after 30 days, so it has to be replaced and restored from the [daily backup](#database-backup) each month.
- Authentication is a single shared API key (set with `STREAMWATCH_API_KEY`), and the dashboard page contains it. It is fine for a demo, not for production.
- There is no rate limiting and no length limit on stream ids. These and other open risks are listed in the [test plan](TEST_PLAN.md#7-open-risks-known-not-yet-fixed).
- Render deploys on every push to `main`; it does not wait for CI to pass.
- The free Render instance sleeps when idle, so cameras are only checked while someone uses the dashboard. After a restart, the half-hour window and the picture ages start again.

## Roadmap

- [x] Persistent storage (SQLite file or PostgreSQL) with a crash test in CI
- [x] Live alarm dashboard
- [x] Real traffic cameras from Ontario 511
- [x] Prometheus metrics, alerts and Grafana dashboard
- [x] Switch the live demo to Render PostgreSQL
- [x] Read the API key from an environment variable
- [x] Pydantic response models, with every error reply in the OpenAPI spec
- [x] Locust run in CI with a latency and error budget
- [x] Property-based, contract and browser tests
- [ ] Add `/healthz` (liveness) and `/readyz` (readiness) endpoints
- [ ] Deploy only after CI passes (Render deploy hook triggered from GitHub Actions)
- [ ] Run a post-deployment smoke test against the live URL
- [ ] Publish the Docker image to GitHub Container Registry
- [ ] Limit `stream_id` length and add rate limiting

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE) © 2026 Farzaneh Kargozari
