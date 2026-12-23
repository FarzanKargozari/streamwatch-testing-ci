"""Functional tests: each endpoint does what the API table in the README says."""

from tests.helpers import AUTH


def test_post_reading_returns_201_and_alarm_state(post):
    response = post("camera-1", loss=3)

    assert response.status_code == 201
    assert response.json() == {"stream_id": "camera-1", "alarm": True}


def test_health_returns_latest_reading(client, post):
    post("camera-1", loss=0.5, latency=10)
    post("camera-1", loss=2.5, latency=40)

    response = client.get("/api/streams/camera-1/health", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == {
        "stream_id": "camera-1",
        "packet_loss_percent": 2.5,
        "latency_ms": 40,
        "alarm": True,
    }


def test_health_of_unknown_stream_is_404(client):
    response = client.get("/api/streams/unknown/health", headers=AUTH)

    assert response.status_code == 404
    assert response.json() == {"detail": "Stream not found"}


def test_stream_list_is_empty_before_any_reading(client):
    response = client.get("/api/streams", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == []


def test_stream_list_shows_latest_reading_per_camera_sorted(client, post):
    post("camera-2", loss=0.5, latency=12)
    post("camera-1", loss=1, latency=10)
    post("camera-1", loss=4, latency=90)

    response = client.get("/api/streams", headers=AUTH)

    assert response.json() == [
        {
            "stream_id": "camera-1",
            "packet_loss_percent": 4,
            "latency_ms": 90,
            "alarm": True,
            "readings": 2,
            "picture_age_seconds": None,
        },
        {
            "stream_id": "camera-2",
            "packet_loss_percent": 0.5,
            "latency_ms": 12,
            "alarm": False,
            "readings": 1,
            "picture_age_seconds": None,
        },
    ]


def test_history_returns_newest_readings_oldest_first(client, post):
    for loss in [0, 1, 2, 3, 4]:
        post("camera-1", loss=loss)

    response = client.get("/api/streams/camera-1/history?limit=3", headers=AUTH)

    assert response.status_code == 200
    assert [r["packet_loss_percent"] for r in response.json()] == [2, 3, 4]
    assert [r["alarm"] for r in response.json()] == [True, True, True]


def test_history_of_unknown_stream_is_404(client):
    response = client.get("/api/streams/unknown/history", headers=AUTH)

    assert response.status_code == 404


def test_stats_count_readings_and_streams(client, post):
    post("camera-1")
    post("camera-1")
    post("camera-2")

    response = client.get("/api/stats", headers=AUTH)

    assert response.json() == {"readings": 3, "streams": 2}


def test_five_cameras_keep_independent_data(client, post):
    for i in range(1, 6):
        assert post(f"camera-{i}", loss=i, latency=i * 10).status_code == 201

    for i in range(1, 6):
        data = client.get(f"/api/streams/camera-{i}/health", headers=AUTH).json()
        assert data == {
            "stream_id": f"camera-{i}",
            "packet_loss_percent": i,
            "latency_ms": i * 10,
            "alarm": i >= 2,
        }


def test_home_redirects_to_dashboard(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/dashboard"


def test_dashboard_is_served_as_html(client):
    response = client.get("/dashboard")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "StreamWatch" in response.text
