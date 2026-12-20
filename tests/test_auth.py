"""Authentication: every data endpoint needs the right API key."""

import pytest
from fastapi.testclient import TestClient

from streamwatch import create_app

PROTECTED = [
    ("POST", "/api/streams/camera-1/telemetry"),
    ("GET", "/api/streams/camera-1/health"),
    ("GET", "/api/streams"),
    ("GET", "/api/streams/camera-1/history"),
    ("GET", "/api/stats"),
]
BODY = {"packet_loss_percent": 1, "latency_ms": 10}


def call(client, method, path, headers=None):
    return client.request(method, path, headers=headers or {}, json=BODY)


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_missing_api_key_is_401(client, method, path):
    assert call(client, method, path).status_code == 401


@pytest.mark.parametrize(("method", "path"), PROTECTED)
@pytest.mark.parametrize("key", ["wrong", "", "training-key ", "TRAINING-KEY"])
def test_wrong_api_key_is_401(client, method, path, key):
    assert call(client, method, path, {"x-api-key": key}).status_code == 401


def test_rejected_reading_is_not_stored(client):
    call(client, "POST", "/api/streams/camera-1/telemetry", {"x-api-key": "wrong"})

    stats = client.get("/api/stats", headers={"x-api-key": "training-key"})

    assert stats.json() == {"readings": 0, "streams": 0}


def test_header_name_is_case_insensitive(client):
    response = call(
        client, "POST", "/api/streams/camera-1/telemetry", {"X-API-KEY": "training-key"}
    )

    assert response.status_code == 201


@pytest.mark.parametrize("path", ["/", "/dashboard", "/docs", "/openapi.json"])
def test_public_pages_need_no_key(client, path):
    assert client.get(path, follow_redirects=False).status_code in (200, 307)


def test_api_key_comes_from_environment(monkeypatch):
    monkeypatch.setenv("STREAMWATCH_API_KEY", "s3cret")
    app = create_app(":memory:")
    try:
        with TestClient(app) as client:
            ok = call(client, "GET", "/api/stats", {"x-api-key": "s3cret"})
            old = call(client, "GET", "/api/stats", {"x-api-key": "training-key"})
            page = client.get("/dashboard").text
    finally:
        app.state.db.close()

    assert ok.status_code == 200
    assert old.status_code == 401
    assert '"s3cret"' in page
    assert "training-key" not in page
