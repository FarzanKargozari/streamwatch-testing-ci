# Changelog

All notable changes to this project are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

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
