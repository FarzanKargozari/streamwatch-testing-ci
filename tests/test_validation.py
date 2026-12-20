"""Input validation: bad input gets a clear 4xx, never a 500 or bad data.

Equivalence partitions and boundaries for every field, malformed bodies,
odd stream ids and the history ``limit`` parameter.
"""

import pytest

from tests.helpers import AUTH

URL = "/api/streams/camera-1/telemetry"


def send_json_text(client, text, content_type="application/json"):
    """Post a raw request body, for cases ``json=`` cannot express."""
    return client.post(
        URL, headers={**AUTH, "content-type": content_type}, content=text
    )


@pytest.mark.parametrize("loss", [0, 0.0001, 50, 99.9999, 100])
def test_packet_loss_inside_range_is_accepted(post, loss):
    assert post(loss=loss).status_code == 201


@pytest.mark.parametrize("loss", [-1, -0.0001, 100.0001, 101, 1e9])
def test_packet_loss_outside_range_is_rejected(post, loss):
    assert post(loss=loss).status_code == 422


@pytest.mark.parametrize("latency", [0, 0.5, 500, 60_000])
def test_latency_zero_or_more_is_accepted(post, latency):
    assert post(latency=latency).status_code == 201


@pytest.mark.parametrize("latency", [-10, -0.0001])
def test_negative_latency_is_rejected(post, latency):
    assert post(latency=latency).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"packet_loss_percent": 1},
        {"latency_ms": 10},
        {"packet_loss_percent": None, "latency_ms": 10},
    ],
)
def test_missing_or_null_fields_are_rejected(client, body):
    response = client.post(URL, headers=AUTH, json=body)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"packet_loss_percent": "1", "latency_ms": 10},
        {"packet_loss_percent": 1, "latency_ms": "10"},
        {"packet_loss_percent": True, "latency_ms": 10},
        {"packet_loss_percent": 1, "latency_ms": False},
        {"packet_loss_percent": [1], "latency_ms": 10},
    ],
)
def test_wrong_types_are_rejected(client, body):
    """Regression for defect D4: strings and booleans used to be accepted."""
    response = client.post(URL, headers=AUTH, json=body)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "text",
    [
        '{"packet_loss_percent": NaN, "latency_ms": 10}',
        '{"packet_loss_percent": 1, "latency_ms": NaN}',
        '{"packet_loss_percent": 1, "latency_ms": Infinity}',
        '{"packet_loss_percent": 1, "latency_ms": 1e400}',
        '{"packet_loss_percent": -Infinity, "latency_ms": 10}',
    ],
)
def test_nan_and_infinity_are_rejected(client, text):
    """Regression for defects D2 and D3.

    NaN used to crash the API with HTTP 500. Infinity used to be stored and
    then returned as ``null``.
    """
    response = send_json_text(client, text)

    assert response.status_code == 422
    stats = client.get("/api/stats", headers=AUTH).json()
    assert stats["readings"] == 0


def test_unknown_fields_are_ignored(client):
    response = client.post(
        URL,
        headers=AUTH,
        json={"packet_loss_percent": 1, "latency_ms": 10, "firmware": "2.1"},
    )

    assert response.status_code == 201


@pytest.mark.parametrize("text", ["", "not json", "{", "[]", "null", "42"])
def test_malformed_body_is_rejected(client, text):
    assert send_json_text(client, text).status_code == 422


def test_non_json_content_type_is_rejected(client):
    response = send_json_text(
        client, "packet_loss_percent=1&latency_ms=10", "text/plain"
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "stream_id",
    ["c", "camera-ü-東京", "CAMERA_01", "a" * 500, "with space", "1"],
)
def test_unusual_stream_ids_round_trip(client, post, stream_id):
    assert post(stream_id, loss=1).status_code == 201

    health = client.get(f"/api/streams/{stream_id}/health", headers=AUTH)

    assert health.status_code == 200
    assert health.json()["stream_id"] == stream_id


def test_stream_ids_are_case_sensitive(client, post):
    post("Camera-1", loss=5)

    response = client.get("/api/streams/camera-1/health", headers=AUTH)

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("limit", "status"), [(0, 422), (1, 200), (200, 200), (201, 422), ("x", 422)]
)
def test_history_limit_boundaries(client, post, limit, status):
    post("camera-1")

    response = client.get(f"/api/streams/camera-1/history?limit={limit}", headers=AUTH)

    assert response.status_code == status


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/streams/camera-1/telemetry"),
        ("PUT", "/api/streams/camera-1/telemetry"),
        ("DELETE", "/api/streams/camera-1/health"),
        ("POST", "/api/stats"),
    ],
)
def test_wrong_http_method_is_405(client, method, path):
    response = client.request(method, path, headers=AUTH)

    assert response.status_code == 405
