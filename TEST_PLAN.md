# StreamWatch test plan

This plan explains **what** is tested, **why**, **how**, and **what is not tested**.
It is kept next to the code and updated in the same pull request as any change
to a requirement or a risk.

## 1. Scope

**In scope**

- The REST API in `streamwatch.py`: telemetry, health, stream list, history, stats
- Input validation, authentication and the alarm rule
- Storage: in-memory SQLite, SQLite file and PostgreSQL
- The live dashboard (`static/dashboard.html`) as a user sees it in a browser
- Behaviour under load and after a hard crash
- The Docker image and the CI pipeline
- `scripts/simulate_cameras.py` (demo traffic generator)

**Out of scope (and why)**

| Not tested | Why |
|---|---|
| Real camera hardware and the Ontario 511 site | Tests use a fake site, so they are repeatable and do not load a public service |
| Production authentication (OAuth, rotation) | The API key is a demo feature by design |
| Render hosting itself | Third-party platform; checked by hand after deploys |
| Browsers other than Chromium | One engine keeps CI fast; the page uses only standard DOM APIs |
| Long soak tests (hours) | Too slow for CI; candidate for a nightly job |

## 2. Risks and how they are covered

Risk-based testing: the highest risks get the most, and the deepest, tests.

| # | Risk | Impact | Likelihood | Covered by |
|---|---|---|---|---|
| K1 | An alarm is missed or raised wrongly near the 2% threshold | High | Medium | Boundary tests, property tests |
| K2 | Bad input crashes the API or is stored as bad data | High | Medium | Validation tests, property fuzzing, contract tests |
| K3 | Requests in parallel corrupt or lose data | High | Medium | Concurrency regression tests, load test |
| K4 | Accepted data is lost after a crash | High | Low | Storage restart tests, crash test |
| K5 | Data is readable or writable without the key | Medium | Low | Auth tests on every endpoint |
| K6 | The dashboard shows the wrong state, or runs injected code | Medium | Medium | Playwright e2e tests (including an XSS check) |
| K7 | The API stops matching its documentation | Medium | Medium | Schemathesis contract tests |
| K8 | Responses get slow under normal load | Medium | Low | Locust load test with p95 and error limits |
| K9 | A dependency or the base image has a known vulnerability | Medium | Medium | pip-audit, Trivy, Dependabot |

## 3. Test levels and tools

| Level | Tool | Where | Runs |
|---|---|---|---|
| Static checks | ruff, black | `pyproject.toml` | Every push |
| Unit and API tests | pytest, FastAPI TestClient | `tests/test_api.py`, `test_alarms.py`, `test_validation.py`, `test_auth.py`, `test_simulator.py` | Every push |
| Property-based tests | Hypothesis | `tests/test_properties.py` | Every push |
| Contract tests | Schemathesis (OpenAPI) | `tests/test_contract.py` | Every push |
| Concurrency tests | pytest + threads | `tests/test_concurrency.py` | Every push |
| Integration (real databases) | pytest + PostgreSQL service | `tests/test_storage.py` | Every push |
| End-to-end (browser) | Playwright + Chromium | `tests/e2e/` | Every push |
| Performance | Locust with pass/fail limits | `locustfile.py` | Every push |
| Resilience | Locust + `docker compose kill` | `scripts/crash_test.sh` | Every push |
| Security | pip-audit, Trivy, Dependabot | CI, `.github/dependabot.yml` | Every push / weekly |

**Techniques used:** equivalence partitioning, boundary value analysis,
property-based testing, fuzzing, contract testing, negative testing,
regression tests for every defect, and mutation checks (breaking the code on
purpose to prove a test catches it).

## 4. Requirements traceability

| ID | Requirement | Tests |
|---|---|---|
| R1 | `POST /telemetry` stores a reading and returns 201 with the alarm state | `test_api.py::test_post_reading_returns_201_and_alarm_state`, `test_properties.py::test_valid_reading_round_trips_exactly` |
| R2 | Packet loss **≥ 2%** raises an alarm; below 2% does not | `test_alarms.py::test_alarm_threshold_boundaries` (0, 1.5, 1.99, 1.999999, 2, 2.000001, 3, 100), property tests |
| R3 | An alarm is logged as a warning | `test_alarms.py::test_alarm_is_logged_as_warning`, `test_healthy_reading_is_not_logged` |
| R4 | Packet loss must be 0–100; latency must be ≥ 0; both must be real numbers | `test_validation.py` (ranges, types, NaN, Infinity, missing fields), `test_properties.py::test_out_of_range_loss_is_always_rejected` |
| R5 | No input may cause a server error | `test_properties.py::test_any_json_body_never_causes_a_server_error`, `test_contract.py` |
| R6 | `GET /health` returns the latest reading; 404 for unknown streams | `test_api.py`, `test_properties.py::test_health_always_shows_the_last_reading` |
| R7 | `GET /streams` lists every stream's latest reading, sorted | `test_api.py::test_stream_list_*` |
| R8 | `GET /history` returns recent readings oldest first; `limit` 1–200 | `test_api.py::test_history_*`, `test_validation.py::test_history_limit_boundaries` |
| R9 | Every data endpoint needs the API key (from `STREAMWATCH_API_KEY`) | `test_auth.py` (missing, wrong, near-miss keys on 5 endpoints) |
| R10 | Streams never mix data | `test_api.py::test_five_cameras_keep_independent_data`, `test_concurrency.py` |
| R11 | Parallel requests never fail or lose readings | `test_concurrency.py` |
| R12 | Data survives a restart with SQLite file or PostgreSQL | `test_storage.py`, `scripts/crash_test.sh` |
| R13 | The API matches its published OpenAPI contract | `test_contract.py` |
| R14 | The dashboard turns a camera red at 2% and back when it recovers | `tests/e2e/test_dashboard_e2e.py::test_camera_turns_red_on_alarm_and_recovers` |
| R15 | Stream names are shown as text, never run as HTML | `tests/e2e/test_dashboard_e2e.py::test_camera_name_cannot_inject_html` |
| R16 | p95 latency ≤ 200 ms and 0% errors with 20 users | Locust job in CI (`--max-p95-ms 200 --max-fail-ratio 0`) |
| R17 | Demo mode is off by default; when on, it fills the dashboard, labels the data as simulated and keeps memory flat | `test_demo.py` |
| R18 | Real cameras: a missing picture counts as a failed check, an unchanged picture is reported, and the developer key never reaches the logs or the page | `test_ontario.py` |

## 5. Defects found

Every defect gets a regression test before it is fixed.

| ID | Defect | Found by | Severity | Fix | Regression test |
|---|---|---|---|---|---|
| D1 | Parallel requests failed with HTTP 500: `cannot start a transaction within a transaction` | Concurrency testing | High | Lock around every database call | `test_concurrency.py` |
| D2 | `NaN` in the body crashed the API with **HTTP 500**: the 422 error echoed the input back, and NaN cannot be written as JSON | Edge-case testing, confirmed by fuzzing | High | Error handler that makes the echoed input JSON-safe | `test_validation.py::test_nan_and_infinity_are_rejected`, `test_properties.py::test_any_json_body_never_causes_a_server_error` |
| D3 | `Infinity` (or `1e400`) latency was **accepted**, stored, and returned as `null`, which breaks the API's own contract | Edge-case testing | Medium | `allow_inf_nan=False` on both fields | `test_validation.py::test_nan_and_infinity_are_rejected` |
| D4 | Strings and booleans were silently accepted as numbers (`"3"`, `true`) | Edge-case testing | Medium | Strict number fields | `test_validation.py::test_wrong_types_are_rejected` |
| D5 | The OpenAPI spec did not list the 401, 404 and 400 replies, so client code built from it would be wrong | Schemathesis | Low | Documented error responses with a model | `test_contract.py` |
| D6 | Every alarm was appended to an in-memory list that was never read or cleared (slow memory leak) | Code review | Low | List removed; alarms are logged instead | `test_alarms.py::test_alarm_is_logged_as_warning` |

## 6. Entry and exit criteria

**A change can be merged when:**

- ruff and black pass
- All tests pass on Python 3.12 and 3.14, including PostgreSQL and the browser tests
- Coverage is **at least 95%** (branch coverage; the build fails below it)
- Every new defect has a regression test
- The load test meets its limits and the crash test loses no data
- pip-audit finds no known vulnerabilities and Trivy finds no fixable critical ones

## 7. Open risks (known, not yet fixed)

- `stream_id` has no length limit (500 characters is accepted). A client could store very long ids.
- The demo API key is visible in the dashboard page by design. Real deployments need real authentication.
- There is no rate limiting, so one client can flood the API.
- One shared database connection behind a lock limits throughput. This is fine for the demo, but a connection pool would be needed at scale.
- Render deploys on push to `main`, not after CI passes.

## 8. How to run

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium     # once, for the browser tests

bash run_tests.sh                          # unit, API, property, contract tests + coverage
pytest -m e2e                              # browser tests (starts its own server)
bash scripts/crash_test.sh sqlite          # needs Docker
```
