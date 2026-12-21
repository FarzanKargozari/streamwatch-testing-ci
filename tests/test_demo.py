"""Demo mode: the hosted service feeds itself simulated camera readings.

Off by default. When on, the dashboard is never empty, it says clearly that
the data is simulated, and memory stays flat because old readings are pruned.
"""

import random
import time
from threading import Event

import pytest
from fastapi.testclient import TestClient
from simulate_cameras import next_reading

from streamwatch import DEMO_KEEP_READINGS, DemoFeed, create_app, simulated_reading
from tests.helpers import API_KEY, AUTH


def wait_for(client: TestClient, readings: int, timeout: float = 5) -> int:
    """Poll /api/stats until at least ``readings`` are stored; return the count."""
    end = time.monotonic() + timeout
    count = 0
    while time.monotonic() < end:
        count = client.get("/api/stats", headers=AUTH).json()["readings"]
        if count >= readings:
            break
        time.sleep(0.05)
    return count


def test_demo_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STREAMWATCH_DEMO_CAMERAS", raising=False)
    app = create_app(":memory:", api_key=API_KEY)
    with TestClient(app) as client:
        time.sleep(0.3)
        assert client.get("/api/stats", headers=AUTH).json()["readings"] == 0
        assert "simulated" not in client.get("/dashboard").text


def test_demo_cameras_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMWATCH_DEMO_CAMERAS", "3")
    assert create_app(":memory:", api_key=API_KEY).state.demo is True


def test_demo_mode_fills_the_dashboard_and_labels_it() -> None:
    app = create_app(":memory:", api_key=API_KEY, demo_cameras=2)
    with TestClient(app) as client:
        assert wait_for(client, 2) >= 2
        streams = client.get("/api/streams", headers=AUTH).json()
        assert [s["stream_id"] for s in streams] == ["camera-1", "camera-2"]
        assert "camera data is simulated" in client.get("/dashboard").text


def test_demo_feed_stops_with_the_server() -> None:
    app = create_app(":memory:", api_key=API_KEY, demo_cameras=1)
    with TestClient(app) as client:
        wait_for(client, 1)
    stopped_at = app.state.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    time.sleep(1.3)
    assert app.state.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == (
        stopped_at
    )


def test_tick_stores_one_reading_per_camera() -> None:
    stored: list[tuple[str, float, float]] = []
    feed = DemoFeed(lambda *r: stored.append(r), lambda *_: None, cameras=3, seed=1)
    feed.tick()
    assert [camera for camera, _, _ in stored] == ["camera-1", "camera-2", "camera-3"]


def test_old_readings_are_pruned_every_60_ticks() -> None:
    pruned: list[tuple[str, int]] = []
    feed = DemoFeed(lambda *_: None, lambda *p: pruned.append(p), cameras=2, seed=1)
    for _ in range(59):
        feed.tick()
    assert pruned == []
    feed.tick()
    assert pruned == [
        ("camera-1", DEMO_KEEP_READINGS),
        ("camera-2", DEMO_KEEP_READINGS),
    ]


def test_prune_keeps_only_the_newest_readings_of_one_stream() -> None:
    app = create_app(":memory:", api_key=API_KEY, demo_cameras=0)
    for loss in range(10):
        app.state.store_reading("camera-1", float(loss), 20.0)
    app.state.store_reading("other", 1.0, 20.0)

    app.state.prune_readings("camera-1", 3)

    with TestClient(app) as client:
        history = client.get("/api/streams/camera-1/history", headers=AUTH).json()
        assert [p["packet_loss_percent"] for p in history] == [7, 8, 9]
        assert client.get("/api/streams/other/health", headers=AUTH).status_code == 200


def test_feed_keeps_running_after_a_storage_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stop = Event()
    calls = 0

    def flaky_store(*_: object) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database is locked")
        stop.set()

    DemoFeed(flaky_store, lambda *_: None, cameras=1).run(stop, interval=0)

    assert calls == 2
    assert "Demo feed failed" in caplog.text


def test_demo_model_matches_the_simulator_script() -> None:
    """The service and scripts/simulate_cameras.py must not drift apart."""
    app_rng, script_rng = random.Random(7), random.Random(7)
    app_bad = script_bad = 0
    for _ in range(2000):
        app_loss, app_lat, app_bad = simulated_reading(app_rng, app_bad)
        script_loss, script_lat, script_bad = next_reading(script_rng, script_bad)
        assert (app_loss, app_lat, app_bad) == (script_loss, script_lat, script_bad)
