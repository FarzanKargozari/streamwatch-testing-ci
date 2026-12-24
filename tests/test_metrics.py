"""Tests for the Prometheus metrics and the Grafana dashboard that uses them."""

import re
from pathlib import Path

from streamwatch import create_app
from tests.helpers import AUTH

MONITORING = Path(__file__).parent.parent / "monitoring"


def test_metrics_need_the_api_key(client):
    assert client.get("/metrics").status_code == 401


def test_metrics_accept_the_key_as_bearer_token(client):
    """Grafana Cloud cannot send the x-api-key header."""
    key = AUTH["x-api-key"]
    good = client.get("/metrics", headers={"Authorization": f"Bearer {key}"})
    wrong = client.get("/metrics", headers={"Authorization": "Bearer wrong"})
    basic = client.get("/metrics", headers={"Authorization": f"Basic {key}"})
    assert (good.status_code, wrong.status_code, basic.status_code) == (200, 401, 401)


def test_metrics_show_newest_reading_and_counts(client, post):
    post("camera-1", loss=5, latency=80)
    post("camera-1", loss=2, latency=60)
    post("camera-1", loss=1.5, latency=20)

    response = client.get("/metrics", headers=AUTH)

    assert response.headers["content-type"].startswith("text/plain")
    lines = response.text.splitlines()
    assert 'streamwatch_packet_loss_percent{camera="camera-1"} 1.5' in lines
    assert 'streamwatch_latency_ms{camera="camera-1"} 20.0' in lines
    assert 'streamwatch_readings_total{camera="camera-1"} 3.0' in lines
    assert 'streamwatch_alarm_readings_total{camera="camera-1"} 2.0' in lines


def test_healthy_camera_has_an_alarm_count_of_zero(client, post):
    """Without the zero, the alarm share of a healthy camera has no value."""
    post("camera-1", loss=0)
    text = client.get("/metrics", headers=AUTH).text
    assert 'streamwatch_alarm_readings_total{camera="camera-1"} 0.0' in text


def test_rejected_reading_is_not_counted(client, post):
    post("camera-1", loss=101)
    assert "camera-1" not in client.get("/metrics", headers=AUTH).text


def test_apps_do_not_share_metrics(client, post):
    post("camera-1")
    other = create_app(":memory:")
    try:
        other.state.store_reading("camera-2", 1, 20)
        assert "camera-2" not in client.get("/metrics", headers=AUTH).text
    finally:
        other.state.db.close()


def test_dashboard_and_alerts_only_use_metrics_that_exist(client, post):
    post("camera-1")
    exported = set(
        re.findall(
            r"^# TYPE (streamwatch_\w+)",
            client.get("/metrics", headers=AUTH).text,
            re.M,
        )
    )
    for file in (
        "grafana/dashboards/cameras.json",
        "grafana/cloud/real-cameras.json",
        "alerts.yml",
    ):
        text = (MONITORING / file).read_text(encoding="utf-8")
        used = set(re.findall(r"streamwatch_\w+", text))
        assert used, file
        assert used <= exported, file
