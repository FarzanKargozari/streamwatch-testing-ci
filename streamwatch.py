"""StreamWatch: a FastAPI service for camera network telemetry.

Cameras (or any client) send packet-loss and latency readings. The service
stores each reading in an in-memory SQLite database and raises an alarm
when packet loss reaches the alarm threshold.
"""

import logging
import sqlite3
from threading import Lock
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

# Training-only API key. Not suitable for production use.
API_KEY = "training-key"

# Packet loss (in percent) at or above this value raises an alarm
ALARM_THRESHOLD_PERCENT = 2


class Telemetry(BaseModel):
    """One network measurement sent by a camera."""

    packet_loss_percent: float = Field(ge=0, le=100)
    latency_ms: float = Field(ge=0)


def create_app() -> FastAPI:
    """Build a new StreamWatch app with its own in-memory database.

    Each call returns a fresh app, so tests never share data.
    """
    app = FastAPI(
        title="StreamWatch",
        description="Camera network telemetry with packet-loss alarms.",
        version="1.1.0",
    )

    # Create an in-memory database
    db = sqlite3.connect(":memory:", check_same_thread=False)

    db.execute("""
        CREATE TABLE readings (
            id INTEGER PRIMARY KEY,
            stream_id TEXT NOT NULL,
            packet_loss REAL NOT NULL,
            latency_ms REAL NOT NULL
        )
    """)

    # Protect the shared SQLite connection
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

        # Store telemetry safely in SQL
        with db_lock:
            db.execute(
                "INSERT INTO readings "
                "(stream_id, packet_loss, latency_ms) "
                "VALUES (?, ?, ?)",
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
                "WHERE stream_id = ? "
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

    return app


# Module-level app, used by `uvicorn streamwatch:app`
app = create_app()
