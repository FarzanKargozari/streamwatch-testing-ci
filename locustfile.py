"""Locust load test: simulated users send telemetry for five cameras."""

import random

from locust import HttpUser, between, task


class StreamWatchUser(HttpUser):
    """A simulated client that posts healthy telemetry readings."""

    # Wait 1–2 seconds between requests
    wait_time = between(1, 2)

    @task
    def send_telemetry(self) -> None:
        """Post one reading for a random camera (camera-1 to camera-5)."""
        camera_id = random.randint(1, 5)

        self.client.post(
            f"/api/streams/camera-{camera_id}/telemetry",
            headers={"x-api-key": "training-key"},
            json={"packet_loss_percent": 1, "latency_ms": 10},
            name="/api/streams/[id]/telemetry",
        )
