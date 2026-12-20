"""StreamWatch: a FastAPI service for camera network telemetry.

Cameras (or any client) send packet-loss and latency readings. The service
stores each reading and raises an alarm when packet loss reaches the alarm
threshold.

Storage is chosen with the ``STREAMWATCH_DB`` environment variable:

- not set or ``:memory:``: in-memory SQLite (data is lost on restart)
- a file path, for example ``/data/streamwatch.db``: SQLite file on disk
- a ``postgresql://`` URL: PostgreSQL

The API key is read from ``STREAMWATCH_API_KEY`` (default: the demo key
``training-key``).
"""

import json
import logging
import math
import os
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

# Demo API key, used when STREAMWATCH_API_KEY is not set.
DEFAULT_API_KEY = "training-key"

# Packet loss (in percent) at or above this value raises an alarm
ALARM_THRESHOLD_PERCENT = 2

# Default storage: in-memory SQLite
DEFAULT_DB = ":memory:"

# The live dashboard page
DASHBOARD_FILE = Path(__file__).parent / "static" / "dashboard.html"


logger = logging.getLogger("streamwatch")


class Telemetry(BaseModel):
    """One network measurement sent by a camera.

    ``strict`` rejects strings and booleans such as ``"3"`` or ``true``, and
    ``allow_inf_nan=False`` rejects ``NaN`` and ``Infinity``. Both were found
    by edge-case testing (see TEST_PLAN.md, defects D3 and D4).
    """

    packet_loss_percent: float = Field(ge=0, le=100, strict=True, allow_inf_nan=False)
    latency_ms: float = Field(ge=0, strict=True, allow_inf_nan=False)


class TelemetryAccepted(BaseModel):
    """Reply to a stored reading."""

    stream_id: str
    alarm: bool


class StreamHealth(BaseModel):
    """Latest reading of one stream."""

    stream_id: str
    packet_loss_percent: float
    latency_ms: float
    alarm: bool


class StreamSummary(StreamHealth):
    """Latest reading of one stream plus how many readings it has."""

    readings: int


class HistoryPoint(BaseModel):
    """One past reading of a stream."""

    packet_loss_percent: float
    latency_ms: float
    alarm: bool


class Stats(BaseModel):
    """How much data is stored."""

    readings: int
    streams: int


class ErrorDetail(BaseModel):
    """Error reply, for example ``{"detail": "Stream not found"}``."""

    detail: str


# Error replies, listed in the OpenAPI spec so clients (and the contract
# tests) know every status code an endpoint can return.
UNAUTHORIZED: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorDetail, "description": "Missing or wrong API key"}
}
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail, "description": "No readings for this stream"}
}
BAD_BODY: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorDetail, "description": "Body could not be parsed"}
}


def json_safe(value: object) -> object:
    """Replace NaN and Infinity (not valid JSON) with strings, recursively."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]
    return value


def is_alarm(packet_loss_percent: float) -> bool:
    """Return True when packet loss is at or above the alarm threshold."""
    return packet_loss_percent >= ALARM_THRESHOLD_PERCENT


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


def create_app(db_url: str | None = None, api_key: str | None = None) -> FastAPI:
    """Build a new StreamWatch app.

    ``db_url`` overrides the ``STREAMWATCH_DB`` environment variable and
    ``api_key`` overrides ``STREAMWATCH_API_KEY``. With the default in-memory
    database each call returns a fresh app, so tests never share data.
    """
    if db_url is None:
        db_url = os.environ.get("STREAMWATCH_DB", DEFAULT_DB)
    if api_key is None:
        api_key = os.environ.get("STREAMWATCH_API_KEY", DEFAULT_API_KEY)

    app = FastAPI(
        title="StreamWatch",
        description="Camera network telemetry with packet-loss alarms.",
        version="1.4.0",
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

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        _: Request, error: RequestValidationError
    ) -> JSONResponse:
        """Return 422 with the usual error list, even for NaN or Infinity input.

        FastAPI's default handler echoes the bad input back. NaN or Infinity
        cannot be written as JSON, so that turned a 422 into a 500 (defect D2).
        """
        detail = json_safe(jsonable_encoder(error.errors()))
        return JSONResponse(status_code=422, content={"detail": detail})

    def check_auth(given_key: str | None) -> None:
        """Reject the request with HTTP 401 if the API key is wrong."""
        if given_key != api_key:
            raise HTTPException(status_code=401, detail="Invalid API key")

    @app.post(
        "/api/streams/{stream_id}/telemetry",
        status_code=201,
        responses={**UNAUTHORIZED, **BAD_BODY},
    )
    def add_telemetry(
        stream_id: str,
        reading: Telemetry,
        x_api_key: str | None = Header(default=None),
    ) -> TelemetryAccepted:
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
        alarm = is_alarm(reading.packet_loss_percent)

        if alarm:
            logger.warning(
                "Alarm for stream %s: %.1f%% packet loss",
                stream_id,
                reading.packet_loss_percent,
            )

        return TelemetryAccepted(stream_id=stream_id, alarm=alarm)

    @app.get("/api/streams/{stream_id}/health", responses={**UNAUTHORIZED, **NOT_FOUND})
    def get_health(
        stream_id: str,
        x_api_key: str | None = Header(default=None),
    ) -> StreamHealth:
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

        return StreamHealth(
            stream_id=stream_id,
            packet_loss_percent=loss,
            latency_ms=latency,
            alarm=is_alarm(loss),
        )

    @app.get("/api/streams", responses=UNAUTHORIZED)
    def list_streams(
        x_api_key: str | None = Header(default=None),
    ) -> list[StreamSummary]:
        """Return every stream with its latest reading, sorted by stream id."""
        check_auth(x_api_key)

        with db_lock:
            rows = db.execute("""
                SELECT r.stream_id, r.packet_loss, r.latency_ms, latest.n
                FROM readings r
                JOIN (
                    SELECT stream_id, MAX(id) AS max_id, COUNT(*) AS n
                    FROM readings
                    GROUP BY stream_id
                ) latest ON r.id = latest.max_id
                ORDER BY r.stream_id
                """).fetchall()

        return [
            StreamSummary(
                stream_id=stream_id,
                packet_loss_percent=loss,
                latency_ms=latency,
                alarm=is_alarm(loss),
                readings=count,
            )
            for stream_id, loss, latency, count in rows
        ]

    @app.get(
        "/api/streams/{stream_id}/history", responses={**UNAUTHORIZED, **NOT_FOUND}
    )
    def get_history(
        stream_id: str,
        limit: int = Query(default=30, ge=1, le=200),
        x_api_key: str | None = Header(default=None),
    ) -> list[HistoryPoint]:
        """Return the most recent readings for a stream, oldest first."""
        check_auth(x_api_key)

        with db_lock:
            rows = db.execute(
                "SELECT packet_loss, latency_ms "
                "FROM readings "
                f"WHERE stream_id = {ph} "
                f"ORDER BY id DESC LIMIT {ph}",
                (stream_id, limit),
            ).fetchall()

        if not rows:
            raise HTTPException(status_code=404, detail="Stream not found")

        return [
            HistoryPoint(
                packet_loss_percent=loss, latency_ms=latency, alarm=is_alarm(loss)
            )
            for loss, latency in reversed(rows)
        ]

    @app.get("/", include_in_schema=False)
    def home() -> RedirectResponse:
        """Send visitors to the live dashboard."""
        return RedirectResponse(url="/dashboard")

    @app.get("/dashboard", include_in_schema=False)
    def dashboard() -> HTMLResponse:
        """Serve the live alarm dashboard (a single HTML page).

        The page needs the API key to call the API, so the configured key is
        written into it. This is fine for a demo, not for real secrets.
        """
        page = DASHBOARD_FILE.read_text(encoding="utf-8")
        page = page.replace('"training-key"', json.dumps(api_key))
        return HTMLResponse(page)

    @app.get("/api/stats", responses=UNAUTHORIZED)
    def get_stats(x_api_key: str | None = Header(default=None)) -> Stats:
        """Return how many readings and streams are stored."""
        check_auth(x_api_key)

        with db_lock:
            readings, streams = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT stream_id) FROM readings"
            ).fetchone()

        return Stats(readings=readings, streams=streams)

    return app


# Module-level app, used by `uvicorn streamwatch:app`
app = create_app()
