# Changelog

All notable changes to this project are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- The Streamlit dashboard shows only the real cameras, with their response times.
- The pipeline runs twice a day instead of every hour, to use fewer Snowflake credits.

### Added
- Real cameras: with `ONTARIO_511_KEY` set, the service checks 24 Ontario 511 traffic cameras for failed checks, response time and stuck pictures.
- Streamlit dashboard for the hourly camera summary (`pipeline/dashboard/`), running inside Snowflake.
- Grafana Cloud dashboard for the live Ontario cameras (`monitoring/grafana/cloud/`).
- `/metrics` endpoint for Prometheus, with alert rules and a Grafana dashboard (`docker compose --profile monitoring up`).

## [1.7.0] - 2026-12-22

### Added
- Hourly Dagster pipeline (`pipeline/`): copies readings to Snowflake and builds packet loss, latency and alarm share per camera and hour.
- Every reading stores the time it arrived (`recorded_at`, UTC). Older databases are upgraded at startup.

### Changed
- Demo mode keeps 2 hours of readings per camera instead of 5 minutes, so the hourly pipeline has time to copy them. An index keeps the dashboard queries fast.

## [1.6.0] - 2026-12-22

### Added
- Daily PostgreSQL backup (`.github/workflows/backup.yml`): each dump is restored into a throwaway database to check it, then kept for 90 days.

### Changed
- Readings are saved in a SQLite file by default instead of in memory, so they survive a crash or restart. The Docker image uses `/data/streamwatch.db`; mount a volume on `/data` to keep the data when the container is removed. Set `STREAMWATCH_DB=:memory:` for the old behaviour.

## [1.5.0] - 2026-12-20

### Added
- Demo mode (`STREAMWATCH_DEMO_CAMERAS`): the service feeds itself simulated readings, so the hosted dashboard is never empty. Off by default.
- The dashboard says clearly when the camera data is simulated.
- `tests/test_demo.py`: 9 tests, including one that keeps the service's camera model and `scripts/simulate_cameras.py` in sync.

### Changed
- Readings are stored through one shared function, used by the API and the demo feed.

## [1.4.0] - 2026-12-20

### Added
- `TEST_PLAN.md`: scope, risks, test levels, requirement-to-test traceability, defect log and exit criteria.
- Property-based tests (Hypothesis) and OpenAPI contract tests (Schemathesis).
- Playwright browser tests for the dashboard, including a stored-XSS check.
- Edge-case tests: boundary values, wrong types, NaN/Infinity, malformed bodies, odd stream ids, wrong HTTP methods, near-miss API keys.
- Locust pass/fail limits (`--max-p95-ms`, `--max-fail-ratio`) and a read/write user mix; load test runs in CI.
- CI jobs: browser tests, pip-audit, Trivy image scan, load test. Dependabot and a pull request template.
- Coverage gate: the build fails below 95% branch coverage.
- `STREAMWATCH_API_KEY` environment variable for the API key.
- Pydantic response models; every error reply (400, 401, 404, 422) is documented in the OpenAPI spec.

### Fixed
- D2: `NaN` in a request crashed the API with HTTP 500 instead of returning 422.
- D3: `Infinity` latency was accepted, stored and returned as `null`.
- D4: strings and booleans (`"3"`, `true`) were silently accepted as numbers.
- D5: 401, 404 and 400 replies were missing from the OpenAPI spec.
- D6: an in-memory alarm list grew forever; alarms are now only logged.

### Changed
- Tests moved to `tests/` with shared fixtures in `conftest.py`, grouped by area.
- Tests check stored data through the API instead of raw SQL.
- `scripts/simulate_cameras.py` retries once on network errors and is unit tested.

### Removed
- Tests that did not test the product: the `get_weather` example, a latency test of a function defined inside the test, and two tests that only exercised `unittest.mock`.
- `network_client.py` (not used by the app; its retry idea now lives in the simulator, with tests).
- Response-time assertions inside unit tests (replaced by the Locust gate).
- `scripts/git_push.sh` (pushed straight to `main`; changes now go through pull requests).

## [1.3.0] - 2026-12-16

### Added
- Live alarm dashboard at `/dashboard` (`/` redirects to it): camera cards turn red at 2% packet loss, with trend lines, summary tiles and an alarm log. Plain HTML, CSS and JavaScript, refreshed every second.
- `GET /api/streams` (every camera with its latest reading) and `GET /api/streams/{id}/history` (recent readings).
- `scripts/simulate_cameras.py`: realistic telemetry with occasional bad patches, for demos.
- Dashboard GIF and screenshot in the README.

## [1.2.0] - 2026-12-16

### Added
- Persistent storage, picked with `STREAMWATCH_DB`: SQLite file or PostgreSQL (in-memory SQLite stays the default).
- `GET /api/stats` endpoint with the number of stored readings and streams.
- `docker-compose.yml` with SQLite-on-a-volume and PostgreSQL setups.
- `scripts/crash_test.sh`: kills the API under Locust load, restarts it and fails if any accepted reading was lost.
- CI: PostgreSQL service for the storage tests, and a crash-test job for both databases.
- Storage tests (data survives a restart) and a decision record for the storage choice.

### Changed
- Docker image creates a `/data` folder owned by the app user for the SQLite file.

## [1.1.0] - 2026-12-03

### Added
- Lint stage in GitHub Actions and Jenkins (ruff + black).
- Test matrix on Python 3.12 and 3.14.
- Docker build and container smoke check in CI.
- Type hints and docstrings for all application code.
- `pyproject.toml` with ruff, black and pytest settings.
- MIT license, `.editorconfig`, `.dockerignore`, CONTRIBUTING and CHANGELOG.
- `scripts/verify_cameras.py` to check stored data after a load test.
- README screenshots, architecture diagrams and an API table.

### Changed
- Locust scenario now spreads load across five cameras.
- Split dependencies into `requirements.txt` (runtime) and `requirements-dev.txt` (tools), so the Docker image is smaller.
- Docker image runs as a non-root user.
- Swagger UI shows the service name, version and description.

## [1.0.0] - 2026-11-18

### Added
- FastAPI telemetry and health endpoints with API-key check and packet-loss alarms.
- In-memory SQLite storage protected by a thread lock.
- 27 pytest tests with 100% coverage of the application modules.
- Locust load test, Dockerfile, GitHub Actions workflow, Jenkinsfile and Render deployment.
