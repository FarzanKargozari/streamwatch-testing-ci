"""StreamWatch: a FastAPI service for camera network telemetry.

Cameras (or any client) send packet-loss and latency readings. The service
stores each reading and raises an alarm when packet loss reaches the alarm
threshold.

Storage is chosen with the ``STREAMWATCH_DB`` environment variable:

- not set or ``:memory:``: in-memory SQLite (data is lost on restart)
- a file path, for example ``/data/streamwatch.db``: SQLite file on disk
- a ``postgresql://`` URL: PostgreSQL
"""

import logging
import os
import sqlite3
from threading import Lock
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

# Training-only API key. Not suitable for production use.
API_KEY = "training-key"

# Packet loss (in percent) at or above this value raises an alarm
ALARM_THRESHOLD_PERCENT = 2

# Default storage: in-memory SQLite
DEFAULT_DB = ":memory:"


class Telemetry(BaseModel):
    """One network measurement sent by a camera."""

    packet_loss_percent: float = Field(ge=0, le=100)
    latency_ms: float = Field(ge=0)


def connect(db_url: str) -> tuple[Any, str, str]:
    """Open the database named by ``db_url``.

    Returns the connection, the SQL parameter placeholder for that database
    and the column definition for an auto-increment primary key.
    """
    if db_url.startswith(("postgresql://", "postgres://")):
        # Imported here so SQLite-only installs do not need psycopg
        import psycopg

        conn = psycopg.connect(db_url, autocommit=True)
        return conn, "%s", "id BIGSERIAL PRIMARY KEY"

    conn = sqlite3.connect(db_url, check_same_thread=False)
    return conn, "?", "id INTEGER PRIMARY KEY"


def create_app(db_url: str | None = None) -> FastAPI:
    """Build a new StreamWatch app.

    ``db_url`` overrides the ``STREAMWATCH_DB`` environment variable. With the
    default in-memory database each call returns a fresh app, so tests never
    share data.
    """
    if db_url is None:
        db_url = os.environ.get("STREAMWATCH_DB", DEFAULT_DB)

    app = FastAPI(
        title="StreamWatch",
        description="Camera network telemetry with packet-loss alarms.",
        version="1.2.0",
    )

    db, ph, id_column = connect(db_url)

    db.execute(f"""
        CREATE TABLE IF NOT EXISTS readings (
            {id_column},
            stream_id TEXT NOT NULL,
            packet_loss REAL NOT NULL,
            latency_ms REAL NOT NULL
        )
    """)
    db.commit()

    # Protect the shared database connection
    db_lock = Lock()

    app.state.db = db
    app.state.alerts = []

    def check_auth(api_key: str | None) -> None:
        """Reject the request with HTTP 401 if the API key is wrong."""
        if api_key != API_KEY:
            raise HTTPException(status_code=401, detail="Invalid API key")

    @app.post("/api/streams/{stream_id}/telemetry", status_code=201)
    def add_telemetry(
        stream_id: str,
        reading: Telemetry,
        x_api_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Store a new measurement and report whether it raised an alarm."""
        check_auth(x_api_key)

        # Store telemetry safely in SQL. The reply is only sent after the
        # commit, so an accepted reading is already on disk.
        with db_lock:
            db.execute(
                "INSERT INTO readings "
                "(stream_id, packet_loss, latency_ms) "
                f"VALUES ({ph}, {ph}, {ph})",
                (stream_id, reading.packet_loss_percent, reading.latency_ms),
            )
            db.commit()

        # Detect excessive packet loss
        alarm = reading.packet_loss_percent >= ALARM_THRESHOLD_PERCENT

        if alarm:
            app.state.alerts.append(stream_id)
            logging.warning("Alarm for stream %s", stream_id)

        return {"stream_id": stream_id, "alarm": alarm}

    @app.get("/api/streams/{stream_id}/health")
    def get_health(
        stream_id: str,
        x_api_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Return the latest measurement for a stream (404 if none)."""
        check_auth(x_api_key)

        # Safely read the latest measurement
        with db_lock:
            row = db.execute(
                "SELECT packet_loss, latency_ms "
                "FROM readings "
                f"WHERE stream_id = {ph} "
                "ORDER BY id DESC LIMIT 1",
                (stream_id,),
            ).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Stream not found")

        loss, latency = row

        return {
            "stream_id": stream_id,
            "packet_loss_percent": loss,
            "latency_ms": latency,
            "alarm": loss >= ALARM_THRESHOLD_PERCENT,
        }

    @app.get("/api/stats")
    def get_stats(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        """Return how many readings and streams are stored."""
        check_auth(x_api_key)

        with db_lock:
            readings, streams = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT stream_id) FROM readings"
            ).fetchone()

        return {"readings": readings, "streams": streams}

    return app


# Module-level app, used by `uvicorn streamwatch:app`
app = create_app()
