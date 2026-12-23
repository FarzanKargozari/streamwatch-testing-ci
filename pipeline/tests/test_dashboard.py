"""The dashboard runs without errors and shows the right totals."""

from datetime import datetime
from pathlib import Path

import duckdb
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from streamwatch_pipeline.warehouse import CREATE_TABLES

APP = str(Path(__file__).parents[1] / "dashboard" / "streamlit_app.py")


@pytest.fixture
def table(tmp_path, monkeypatch):
    path = tmp_path / "warehouse.duckdb"
    monkeypatch.setenv("DUCKDB_PATH", str(path))
    st.cache_data.clear()
    with duckdb.connect(str(path)) as conn:
        for statement in CREATE_TABLES:
            conn.execute(statement)
    return path


def metrics(app):
    return {metric.label: metric.value for metric in app.metric}


def test_totals_and_period_filter(table):
    with duckdb.connect(str(table)) as conn:
        conn.executemany(
            "INSERT INTO camera_health_hourly VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (datetime(2026, 1, 9, 12), "camera-1", 100, 1, 3, 20, 10, 10),
                (datetime(2026, 1, 9, 12), "camera-2", 300, 2, 9, 50, 90, 30),
                (datetime(2026, 1, 5, 12), "camera-3", 600, 5, 9, 90, 600, 100),
            ],
        )
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception
    assert metrics(app) == {
        "Cameras": "2",
        "Readings": "400",
        "Readings in alarm": "25.0%",  # weighted, not the mean of 10 and 30
        "Most alarms": "camera-2",
    }

    app.selectbox[0].select("Last 7 days").run()
    assert not app.exception
    assert metrics(app)["Most alarms"] == "camera-3"
    assert metrics(app)["Readings"] == "1,000"


def test_real_cameras_are_not_mixed_with_simulated_ones(table):
    hour = datetime(2026, 1, 9, 12)
    with duckdb.connect(str(table)) as conn:
        conn.executemany(
            "INSERT INTO camera_health_hourly VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (hour, "camera-1", 3600, 2, 9, 50, 900, 25),
                (hour, "Highway 401 at Bayview Avenue", 12, 0, 0, 120, 0, 0),
                (hour, "Highway 3 in Hearthwood Tunnel", 12, 0, 0, 2400, 0, 0),
            ],
        )
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception
    assert metrics(app) == {
        "Cameras": "2",
        "Readings": "24",
        "Readings in alarm": "0.0%",
        "Slowest camera": "Highway 3 in Hearthwood Tunnel",
    }
    assert "Open Government Licence" in app.caption[0].value

    app.radio[0].set_value("Simulated cameras").run()
    assert not app.exception
    assert metrics(app)["Most alarms"] == "camera-1"
    assert "simulated" in app.caption[0].value


def test_small_integer_columns_do_not_overflow(table):
    """Snowflake returns small counts as int8, where 100 * 23 wraps around."""
    with duckdb.connect(str(table)) as conn:
        for column in ("readings", "alarm_readings"):
            conn.execute(
                f"ALTER TABLE camera_health_hourly ALTER {column} TYPE TINYINT"
            )
        conn.executemany(
            "INSERT INTO camera_health_hourly VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (datetime(2026, 1, 9, 12), "camera-8", 59, 1, 3, 20, 14, 23.7),
                (datetime(2026, 1, 9, 12), "camera-19", 59, 2, 9, 50, 23, 39.0),
            ],
        )
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception
    assert metrics(app)["Most alarms"] == "camera-19"
    assert app.dataframe[0].value["alarm_percent"].tolist() == [38.98, 23.73]


def test_empty_table_shows_a_message(table):
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception
    assert "No data yet" in app.info[0].value
