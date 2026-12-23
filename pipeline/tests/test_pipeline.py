"""End-to-end pipeline tests: real PostgreSQL source, DuckDB as the warehouse.

They run only when ``SOURCE_DATABASE_URL`` points at a throwaway PostgreSQL
database (CI starts one). The ``readings`` table there is dropped and recreated.
"""

import os
from datetime import UTC, datetime, timedelta

import duckdb
import psycopg
import pytest

from streamwatch_pipeline.cost import has_new_data
from streamwatch_pipeline.definitions import defs

if not os.environ.get("SOURCE_DATABASE_URL"):
    pytest.skip("SOURCE_DATABASE_URL is not set", allow_module_level=True)

# Middle of the current hour, so offsets of a few minutes stay inside it
NOW = datetime.now(UTC).replace(minute=30, second=0, microsecond=0)


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.delenv("SNOWFLAKE_ACCOUNT", raising=False)
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "warehouse.duckdb"))
    with psycopg.connect(os.environ["SOURCE_DATABASE_URL"], autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS readings")
        conn.execute(
            "CREATE TABLE readings (id BIGSERIAL PRIMARY KEY, "
            "stream_id TEXT NOT NULL, packet_loss REAL NOT NULL, "
            "latency_ms REAL NOT NULL, recorded_at TIMESTAMPTZ)"
        )
        yield conn


def add(source, camera, loss, latency=20, at=NOW):
    source.execute(
        "INSERT INTO readings (stream_id, packet_loss, latency_ms, recorded_at) "
        "VALUES (%s, %s, %s, %s)",
        (camera, loss, latency, at),
    )


def run():
    return defs.resolve_job_def("hourly_camera_health").execute_in_process(
        raise_on_error=False
    )


def query(sql):
    with duckdb.connect(os.environ["DUCKDB_PATH"]) as conn:
        return conn.execute(sql).fetchall()


def test_hourly_summary_per_camera(source):
    for loss in (0, 1, 2, 5):  # exactly 2% is an alarm, as in the app
        add(source, "camera-1", loss, latency=10)
    add(source, "camera-2", 1, latency=30)
    add(source, "camera-1", 1, at=NOW - timedelta(hours=1))

    assert run().success

    hour = NOW.replace(minute=0, tzinfo=None)
    assert query("SELECT * FROM camera_health_hourly ORDER BY hour_utc, camera_id") == [
        (hour - timedelta(hours=1), "camera-1", 1, 1, 1, 20, 0, 0),
        (hour, "camera-1", 4, 2, 5, 10, 2, 50),
        (hour, "camera-2", 1, 1, 1, 30, 0, 0),
    ]


def test_second_run_loads_only_new_readings(source):
    add(source, "camera-1", 1)
    assert run().success
    assert run().success
    assert query("SELECT COUNT(*) FROM raw_readings") == [(1,)]

    add(source, "camera-1", 3)
    assert run().success
    assert query("SELECT COUNT(*) FROM raw_readings") == [(2,)]
    assert query("SELECT readings, alarm_readings FROM camera_health_hourly") == [
        (2, 1)
    ]


def test_readings_deleted_by_the_app_stay_in_the_warehouse(source):
    add(source, "camera-1", 1)
    assert run().success
    source.execute("DELETE FROM readings")
    assert run().success
    assert query("SELECT readings FROM camera_health_hourly") == [(1,)]


def test_readings_without_a_time_are_skipped(source):
    add(source, "camera-1", 1, at=None)
    add(source, "camera-1", 1)
    assert run().success
    assert query("SELECT COUNT(*) FROM raw_readings") == [(1,)]


def test_empty_source_is_not_an_error(source):
    assert run().success


def test_idle_hours_are_skipped(source):
    assert not has_new_data()
    add(source, "camera-1", 1, at=datetime.now(UTC) - timedelta(hours=30))
    assert not has_new_data()
    add(source, "camera-1", 1, at=datetime.now(UTC))
    assert has_new_data()


def test_bad_data_stops_the_summary(source):
    add(source, "camera-1", 150)
    assert not run().success
    assert query("SELECT COUNT(*) FROM camera_health_hourly") == [(0,)]
