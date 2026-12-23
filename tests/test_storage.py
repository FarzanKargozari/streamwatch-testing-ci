"""Storage tests: data must survive a restart when a persistent database is used.

The PostgreSQL tests run only when ``STREAMWATCH_TEST_POSTGRES_URL`` is set
(CI starts a PostgreSQL service and sets it).
"""

import os
import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from streamwatch import create_app
from tests.helpers import AUTH

POSTGRES_URL = os.environ.get("STREAMWATCH_TEST_POSTGRES_URL")


def post_reading(client, stream_id, loss, latency=20):
    return client.post(
        f"/api/streams/{stream_id}/telemetry",
        headers=AUTH,
        json={"packet_loss_percent": loss, "latency_ms": latency},
    )


def restart_and_check(db_url):
    """Write with one app, then read back with a brand-new app (a 'restart')."""
    first = create_app(db_url)
    with TestClient(first) as client:
        assert post_reading(client, "camera-01", 1).status_code == 201
        assert post_reading(client, "camera-01", 3, latency=40).status_code == 201
        assert post_reading(client, "camera-02", 0.5).status_code == 201
    first.state.db.close()

    second = create_app(db_url)
    try:
        with TestClient(second) as client:
            response = client.get("/api/streams/camera-01/health", headers=AUTH)
            assert response.status_code == 200
            assert response.json() == {
                "stream_id": "camera-01",
                "packet_loss_percent": 3,
                "latency_ms": 40,
                "alarm": True,
            }

            stats = client.get("/api/stats", headers=AUTH)
            assert stats.status_code == 200
            assert stats.json() == {"readings": 3, "streams": 2}

            # Dashboard queries work on this database too
            streams = client.get("/api/streams", headers=AUTH).json()
            assert [(s["stream_id"], s["readings"]) for s in streams] == [
                ("camera-01", 2),
                ("camera-02", 1),
            ]

            history = client.get("/api/streams/camera-01/history", headers=AUTH)
            assert [r["packet_loss_percent"] for r in history.json()] == [1, 3]
    finally:
        second.state.db.close()


def test_sqlite_file_survives_restart(tmp_path):
    restart_and_check(str(tmp_path / "streamwatch.db"))


def test_memory_database_is_empty_after_restart():
    first = create_app(":memory:")
    with TestClient(first) as client:
        assert post_reading(client, "camera-01", 1).status_code == 201
    first.state.db.close()

    second = create_app(":memory:")
    try:
        with TestClient(second) as client:
            response = client.get("/api/stats", headers=AUTH)
            assert response.json() == {"readings": 0, "streams": 0}
    finally:
        second.state.db.close()


def test_database_from_environment(tmp_path, monkeypatch):
    db_file = tmp_path / "from-env.db"
    monkeypatch.setenv("STREAMWATCH_DB", str(db_file))

    app = create_app()
    try:
        with TestClient(app) as client:
            assert post_reading(client, "camera-01", 1).status_code == 201
    finally:
        app.state.db.close()

    assert db_file.exists()


def test_default_storage_survives_restart(tmp_path, monkeypatch):
    """With no settings at all, readings are on disk, not in memory."""
    monkeypatch.delenv("STREAMWATCH_DB", raising=False)
    monkeypatch.chdir(tmp_path)

    restart_and_check(None)

    assert (tmp_path / "streamwatch.db").exists()


def test_database_from_an_older_version_is_upgraded(tmp_path):
    """Before 1.7.0 there was no recorded_at column. Old data must survive."""
    db_file = tmp_path / "old.db"
    old = sqlite3.connect(db_file)
    old.execute(
        "CREATE TABLE readings (id INTEGER PRIMARY KEY, stream_id TEXT NOT NULL, "
        "packet_loss REAL NOT NULL, latency_ms REAL NOT NULL)"
    )
    old.execute("INSERT INTO readings VALUES (1, 'camera-01', 1, 20)")
    old.commit()
    old.close()

    for _ in range(2):  # the upgrade must also be safe to run again
        app = create_app(str(db_file))
        with TestClient(app) as client:
            assert post_reading(client, "camera-01", 3).status_code == 201
        app.state.db.close()

    new = sqlite3.connect(db_file)
    times = [row[0] for row in new.execute("SELECT recorded_at FROM readings")]
    new.close()
    assert times[0] is None
    assert all(datetime.fromisoformat(t).tzinfo is not None for t in times[1:])
    assert len(times) == 3


def test_stats_requires_api_key():
    app = create_app(":memory:")
    try:
        with TestClient(app) as client:
            assert client.get("/api/stats").status_code == 401
    finally:
        app.state.db.close()


@pytest.fixture
def postgres_url():
    if not POSTGRES_URL:
        pytest.skip("STREAMWATCH_TEST_POSTGRES_URL is not set")

    import psycopg

    # Start from an empty table so the test is repeatable
    with psycopg.connect(POSTGRES_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS readings")

    return POSTGRES_URL


def test_postgres_survives_restart(postgres_url):
    restart_and_check(postgres_url)
