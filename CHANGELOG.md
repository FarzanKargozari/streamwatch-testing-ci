# Changelog

All notable changes to this project are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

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
