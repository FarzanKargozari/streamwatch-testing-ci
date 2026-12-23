"""StreamWatch: a FastAPI service for camera network telemetry.

Cameras (or any client) send packet-loss and latency readings. The service
stores each reading and raises an alarm when packet loss reaches the alarm
threshold.

Storage is chosen with the ``STREAMWATCH_DB`` environment variable:

- not set: SQLite file ``streamwatch.db`` in the working directory (the Docker
  image sets ``/data/streamwatch.db``)
- a file path, for example ``/data/streamwatch.db``: SQLite file on disk
- ``:memory:``: in-memory SQLite, for tests (data is lost on restart)
- a ``postgresql://`` URL: PostgreSQL

The API key is read from ``STREAMWATCH_API_KEY`` (default: the demo key
``training-key``).

Demo mode: set ``STREAMWATCH_DEMO_CAMERAS`` (for example ``6``) and the
service feeds itself simulated readings for that many cameras, so the hosted
dashboard always has data. It is off by default.

Real cameras: set ``ONTARIO_511_KEY`` (a free Ontario 511 developer key) and
the service checks real traffic cameras instead, see ``ontario.py``.
"""

import json
import logging
import math
import os
import random
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    generate_latest,
)
from pydantic import BaseModel, Field

from ontario import OntarioFeed

# Demo API key, used when STREAMWATCH_API_KEY is not set.
DEFAULT_API_KEY = "training-key"

# Packet loss (in percent) at or above this value raises an alarm
ALARM_THRESHOLD_PERCENT = 2

# Default storage: a SQLite file, so readings survive a crash or restart
DEFAULT_DB = "streamwatch.db"

# Demo mode: readings kept per simulated camera (one per second, so 2 hours).
# The hourly pipeline copies them to the warehouse before they are deleted.
DEMO_KEEP_READINGS = 7200

# The live dashboard page
DASHBOARD_FILE = Path(__file__).parent / "static" / "dashboard.html"

# What the dashboard says when it shows real cameras
REAL_CAMERAS_JS = "const REAL_CAMERAS = true"
REAL_CAMERAS_NOTICE = (
    '<p class="demo-notice">Real traffic cameras, checked every 5 minutes. '
    "Failed checks: share of the last half hour. Data: "
    '<a href="https://511on.ca">Ontario 511</a>, '
    '<a href="https://www.ontario.ca/page/open-government-licence-ontario">'
    "Open Government Licence – Ontario</a>.</p>"
)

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
    """Latest reading of one stream plus how many readings it has.

    ``picture_age_seconds`` is only known for real cameras: the time since
    their picture last changed. An old picture means the camera is stuck.
    """

    readings: int
    picture_age_seconds: float | None = None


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


def simulated_reading(
    rng: random.Random, bad_ticks_left: int
) -> tuple[float, float, int]:
    """Return (packet loss, latency, bad ticks left) for one simulated camera.

    A healthy camera has low loss. Now and then a "bad patch" of 3 to 8
    readings starts, with packet loss above the alarm threshold. It matches
    ``next_reading`` in scripts/simulate_cameras.py (a test checks this).
    """
    if bad_ticks_left == 0 and rng.random() < 0.04:
        bad_ticks_left = rng.randint(3, 8)

    if bad_ticks_left > 0:
        loss = round(rng.uniform(2.2, 9.0), 1)
        latency = float(round(rng.uniform(120, 400)))
        return loss, latency, bad_ticks_left - 1

    loss = round(min(1.9, max(0.0, rng.gauss(0.5, 0.35))), 1)
    latency = float(round(max(5.0, rng.gauss(25, 8))))
    return loss, latency, 0


class Metrics:
    """Prometheus metrics, one set per app so tests do not share numbers.

    The numbers start at zero when the service starts. Prometheus handles
    such counter resets itself.
    """

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        labels = ["camera"]
        self.loss = Gauge(
            "streamwatch_packet_loss_percent",
            "Packet loss of the newest reading",
            labels,
            registry=self.registry,
        )
        self.latency = Gauge(
            "streamwatch_latency_ms",
            "Latency of the newest reading",
            labels,
            registry=self.registry,
        )
        self.last_reading = Gauge(
            "streamwatch_last_reading_timestamp_seconds",
            "Unix time of the newest reading",
            labels,
            registry=self.registry,
        )
        self.readings = Counter(
            "streamwatch_readings_total",
            "Readings stored",
            labels,
            registry=self.registry,
        )
        self.alarms = Counter(
            "streamwatch_alarm_readings_total",
            "Readings at or above the alarm threshold",
            labels,
            registry=self.registry,
        )

        self.picture_changed = Gauge(
            "streamwatch_picture_changed_timestamp_seconds",
            "Unix time when the picture of a real camera last changed",
            labels,
            registry=self.registry,
        )

    def record(self, camera: str, loss: float, latency: float) -> None:
        """Count one stored reading."""
        self.loss.labels(camera).set(loss)
        self.latency.labels(camera).set(latency)
        self.last_reading.labels(camera).set_to_current_time()
        self.readings.labels(camera).inc()
        self.alarms.labels(camera).inc(1 if is_alarm(loss) else 0)


class DemoFeed:
    """Writes simulated readings for a few cameras, one round per tick.

    Used only in demo mode, so the public dashboard is never empty. Old
    readings of the simulated cameras are deleted, so memory stays flat.
    """

    def __init__(
        self,
        store: Callable[[str, float, float], None],
        prune: Callable[[str, int], None],
        cameras: int,
        seed: int | None = None,
    ) -> None:
        self.store = store
        self.prune = prune
        self.cameras = [f"camera-{i}" for i in range(1, cameras + 1)]
        self.rng = random.Random(seed)
        self.bad_ticks_left = dict.fromkeys(self.cameras, 0)
        self.ticks = 0

    def tick(self) -> None:
        """Store one reading per camera; prune old ones every 60 ticks."""
        for camera in self.cameras:
            loss, latency, self.bad_ticks_left[camera] = simulated_reading(
                self.rng, self.bad_ticks_left[camera]
            )
            self.store(camera, loss, latency)
        self.ticks += 1
        if self.ticks % 60 == 0:
            for camera in self.cameras:
                self.prune(camera, DEMO_KEEP_READINGS)

    def run(self, stop: Event, interval: float = 1.0) -> None:
        """Tick until ``stop`` is set. Errors are logged, never raised."""
        while not stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("Demo feed failed to store a reading")
            stop.wait(interval)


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


def add_recorded_at(db: Any) -> None:  # noqa: ANN401
    """Add the ``recorded_at`` column (UTC) to databases made before 1.7.0.

    Readings stored before the upgrade keep NULL: their time is unknown.
    """
    columns = [c[0] for c in db.execute("SELECT * FROM readings LIMIT 0").description]
    if "recorded_at" not in columns:
        kind = "TEXT" if isinstance(db, sqlite3.Connection) else "TIMESTAMPTZ"
        db.execute(f"ALTER TABLE readings ADD COLUMN recorded_at {kind}")


def create_app(
    db_url: str | None = None,
    api_key: str | None = None,
    demo_cameras: int | None = None,
    ontario_key: str | None = None,
) -> FastAPI:
    """Build a new StreamWatch app.

    ``db_url`` overrides the ``STREAMWATCH_DB`` environment variable,
    ``api_key`` overrides ``STREAMWATCH_API_KEY`` and ``demo_cameras``
    overrides ``STREAMWATCH_DEMO_CAMERAS``. ``ontario_key`` overrides
    ``ONTARIO_511_KEY`` and switches the simulated cameras off.
    Tests pass ``":memory:"``, so each of them gets a fresh app and they never
    share data.
    """
    if db_url is None:
        db_url = os.environ.get("STREAMWATCH_DB", DEFAULT_DB)
    if api_key is None:
        api_key = os.environ.get("STREAMWATCH_API_KEY", DEFAULT_API_KEY)
    if demo_cameras is None:
        demo_cameras = int(os.environ.get("STREAMWATCH_DEMO_CAMERAS", "0"))
    if ontario_key is None:
        ontario_key = os.environ.get("ONTARIO_511_KEY", "")
    if ontario_key:
        demo_cameras = 0

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        """Run the camera feed (if one is enabled) while the server is up."""
        if ontario:
            feed = ontario
        elif demo_cameras > 0:
            feed = DemoFeed(store_reading, prune_readings, demo_cameras)
            logger.info("Demo mode: simulating %d cameras", demo_cameras)
        else:
            yield
            return
        stop = Event()
        thread = Thread(target=feed.run, args=(stop,), daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=5)

    app = FastAPI(
        title="StreamWatch",
        description="Camera network telemetry with packet-loss alarms.",
        version="1.8.0",
        lifespan=lifespan,
    )
    app.state.demo = demo_cameras > 0

    db, ph, id_column = connect(db_url)

    db.execute(f"""
        CREATE TABLE IF NOT EXISTS readings (
            {id_column},
            stream_id TEXT NOT NULL,
            packet_loss REAL NOT NULL,
            latency_ms REAL NOT NULL
        )
    """)
    add_recorded_at(db)
    db.execute(
        "CREATE INDEX IF NOT EXISTS readings_stream_id_id ON readings (stream_id, id)"
    )
    db.commit()

    # Protect the shared database connection
    db_lock = Lock()

    app.state.db = db
    metrics = Metrics()

    def store_reading(stream_id: str, loss: float, latency: float) -> None:
        """Insert one reading. It is committed before this returns."""
        with db_lock:
            db.execute(
                "INSERT INTO readings "
                "(stream_id, packet_loss, latency_ms, recorded_at) "
                f"VALUES ({ph}, {ph}, {ph}, {ph})",
                (stream_id, loss, latency, datetime.now(UTC).isoformat()),
            )
            db.commit()
        metrics.record(stream_id, loss, latency)

    def prune_readings(stream_id: str, keep: int) -> None:
        """Delete all but the newest ``keep`` readings of one stream."""
        with db_lock:
            db.execute(
                f"DELETE FROM readings WHERE stream_id = {ph} AND id <= ("
                f"SELECT id FROM readings WHERE stream_id = {ph} "
                f"ORDER BY id DESC LIMIT 1 OFFSET {ph})",
                (stream_id, stream_id, keep),
            )
            db.commit()

    ontario = None
    if ontario_key:
        ontario = OntarioFeed(
            ontario_key,
            store_reading,
            lambda name: metrics.picture_changed.labels(name).set_to_current_time(),
        )
    app.state.ontario = ontario

    app.state.store_reading = store_reading
    app.state.prune_readings = prune_readings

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

        # The reply is only sent after the commit, so an accepted reading
        # is already on disk.
        store_reading(stream_id, reading.packet_loss_percent, reading.latency_ms)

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
        """Return every stream with its latest reading, sorted by stream id.

        With real cameras on, only those are listed: the database can still
        hold readings of the simulated cameras from before.
        """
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
                picture_age_seconds=ontario.picture_age(stream_id) if ontario else None,
            )
            for stream_id, loss, latency, count in rows
            if ontario is None or stream_id in ontario.cameras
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
        if ontario:
            page = page.replace("const REAL_CAMERAS = false", REAL_CAMERAS_JS)
            page = page.replace("<!-- demo-notice -->", REAL_CAMERAS_NOTICE)
        if app.state.demo:
            page = page.replace(
                "<!-- demo-notice -->",
                '<p class="demo-notice">Demo: the camera data is simulated by '
                "the service itself, not sent by real cameras.</p>",
            )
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

    @app.get("/metrics", include_in_schema=False)
    def get_metrics(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> Response:
        """Return the numbers Prometheus collects, in its text format.

        Grafana Cloud can only send the key as a bearer token, so both work.
        """
        scheme, _, token = (authorization or "").partition(" ")
        if x_api_key is None and scheme.lower() == "bearer":
            x_api_key = token
        check_auth(x_api_key)
        return Response(
            generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST
        )

    return app


# Module-level app, used by `uvicorn streamwatch:app`
app = create_app()
