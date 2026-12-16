"""Tests for the dashboard page and the endpoints it reads."""

import pytest
from fastapi.testclient import TestClient

from streamwatch import create_app

AUTH = {"x-api-key": "training-key"}


@pytest.fixture
def client():
    app = create_app(":memory:")

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.state.db.close()


def post_reading(client, stream_id, loss, latency=20):
    response = client.post(
        f"/api/streams/{stream_id}/telemetry",
        headers=AUTH,
        json={"packet_loss_percent": loss, "latency_ms": latency},
    )
    assert response.status_code == 201


# TEST: Stream list is empty before any reading arrives
def test_stream_list_empty(client):
    response = client.get("/api/streams", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == []


# TEST: Stream list shows the latest reading of every camera, sorted by id
def test_stream_list_latest_per_camera(client):
    post_reading(client, "camera-2", 0.5, latency=12)
    post_reading(client, "camera-1", 1, latency=10)
    post_reading(client, "camera-1", 4, latency=90)

    response = client.get("/api/streams", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == [
        {
            "stream_id": "camera-1",
            "packet_loss_percent": 4,
            "latency_ms": 90,
            "alarm": True,
            "readings": 2,
        },
        {
            "stream_id": "camera-2",
            "packet_loss_percent": 0.5,
            "latency_ms": 12,
            "alarm": False,
            "readings": 1,
        },
    ]


# TEST: History returns the newest readings, oldest first
def test_history_order_and_limit(client):
    for loss in [0, 1, 2, 3, 4]:
        post_reading(client, "camera-1", loss)

    response = client.get("/api/streams/camera-1/history?limit=3", headers=AUTH)

    assert response.status_code == 200
    assert [r["packet_loss_percent"] for r in response.json()] == [2, 3, 4]
    assert [r["alarm"] for r in response.json()] == [True, True, True]


# TEST: History of an unknown camera is 404
def test_history_unknown_stream(client):
    response = client.get("/api/streams/unknown/history", headers=AUTH)

    assert response.status_code == 404


# TEST: History limit must be between 1 and 200
@pytest.mark.parametrize("limit", [0, 201])
def test_history_limit_validation(client, limit):
    response = client.get(f"/api/streams/camera-1/history?limit={limit}", headers=AUTH)

    assert response.status_code == 422


# TEST: New endpoints need the API key
@pytest.mark.parametrize("path", ["/api/streams", "/api/streams/camera-1/history"])
def test_new_endpoints_require_api_key(client, path):
    assert client.get(path).status_code == 401


# TEST: The home page sends visitors to the dashboard
def test_home_redirects_to_dashboard(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/dashboard"


# TEST: The dashboard page is served as HTML
def test_dashboard_page(client):
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "StreamWatch" in response.text
    assert "/api/streams" in response.text
