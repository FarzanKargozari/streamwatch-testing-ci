"""Locust load test: cameras send telemetry while clients read stream health.

Pass/fail limits (service level objectives) are optional command-line flags:

    locust -f locustfile.py --headless -H http://127.0.0.1:8000 \\
        -u 20 -r 5 -t 60s --max-p95-ms 100 --max-fail-ratio 0

If a limit is broken, Locust exits with code 1, so CI fails.
"""

import logging
import random

from locust import HttpUser, between, events, task
from locust.env import Environment

HEADERS = {"x-api-key": "training-key"}
CAMERAS = 5


@events.init_command_line_parser.add_listener
def add_slo_options(parser) -> None:  # noqa: ANN001 (Locust's own parser type)
    """Add the pass/fail limit flags."""
    parser.add_argument("--max-p95-ms", type=float, default=None)
    parser.add_argument("--max-fail-ratio", type=float, default=None)


@events.quitting.add_listener
def check_slos(environment: Environment, **_: object) -> None:
    """Fail the run (exit code 1) if a pass/fail limit was broken."""
    options = environment.parsed_options
    total = environment.stats.total
    if total.num_requests == 0:
        return

    p95 = total.get_response_time_percentile(0.95)
    problems = []
    if options.max_p95_ms is not None and p95 > options.max_p95_ms:
        problems.append(f"p95 {p95:.0f} ms > {options.max_p95_ms:.0f} ms")
    if options.max_fail_ratio is not None and total.fail_ratio > options.max_fail_ratio:
        problems.append(
            f"fail ratio {total.fail_ratio:.2%} > {options.max_fail_ratio:.2%}"
        )

    summary = (
        f"{total.num_requests} requests, {total.num_failures} failures, "
        f"p95 {p95:.0f} ms, {total.total_rps:.1f} req/s"
    )
    if problems:
        logging.error("SLO FAILED: %s (%s)", "; ".join(problems), summary)
        environment.process_exit_code = 1
    else:
        logging.info("SLO passed: %s", summary)


class CameraUser(HttpUser):
    """A camera that sends a healthy reading every 1-2 seconds."""

    weight = 3
    wait_time = between(1, 2)

    @task
    def send_telemetry(self) -> None:
        """Post one reading for a random camera (camera-1 to camera-5)."""
        camera_id = random.randint(1, CAMERAS)
        self.client.post(
            f"/api/streams/camera-{camera_id}/telemetry",
            headers=HEADERS,
            json={"packet_loss_percent": 1, "latency_ms": 10},
            name="/api/streams/[id]/telemetry",
        )


class ViewerUser(HttpUser):
    """Someone watching the dashboard: reads the stream list and health."""

    weight = 1
    wait_time = between(1, 2)

    @task(3)
    def list_streams(self) -> None:
        """Read every stream, like the dashboard does each second."""
        self.client.get("/api/streams", headers=HEADERS)

    @task(1)
    def read_health(self) -> None:
        """Read one camera's latest health. 404 is fine before it has data."""
        camera_id = random.randint(1, CAMERAS)
        with self.client.get(
            f"/api/streams/camera-{camera_id}/health",
            headers=HEADERS,
            name="/api/streams/[id]/health",
            catch_response=True,
        ) as response:
            if response.status_code in (200, 404):
                response.success()
