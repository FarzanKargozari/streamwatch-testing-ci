"""Shared fixtures and helpers for the StreamWatch test suite."""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from streamwatch import create_app
from tests.helpers import API_KEY, AUTH


@pytest.fixture
def client() -> Iterator[TestClient]:
    """A fresh app with its own empty in-memory database."""
    app = create_app(":memory:", api_key=API_KEY, demo_cameras=0)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.state.db.close()


@pytest.fixture
def post(client: TestClient) -> Callable[..., Response]:
    """Send one telemetry reading: ``post("camera-1", loss=3, latency=20)``."""

    def _post(stream_id: str = "camera-1", loss: float = 1, latency: float = 20):
        return client.post(
            f"/api/streams/{stream_id}/telemetry",
            headers=AUTH,
            json={"packet_loss_percent": loss, "latency_ms": latency},
        )

    return _post
