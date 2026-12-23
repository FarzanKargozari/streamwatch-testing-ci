"""Warehouse connection and SQL.

The warehouse is Snowflake when ``SNOWFLAKE_ACCOUNT`` is set. Otherwise it is a
local DuckDB file, so the pipeline can be run and tested without an account.
The SQL below runs unchanged on both.
"""

import base64
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

Row = tuple[int, str, float, float, datetime]

CREATE_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS raw_readings (
        reading_id BIGINT NOT NULL,
        camera_id VARCHAR NOT NULL,
        packet_loss_percent DOUBLE NOT NULL,
        latency_ms DOUBLE NOT NULL,
        recorded_at TIMESTAMP NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS camera_health_hourly (
        hour_utc TIMESTAMP NOT NULL,
        camera_id VARCHAR NOT NULL,
        readings BIGINT NOT NULL,
        avg_packet_loss_percent DOUBLE NOT NULL,
        max_packet_loss_percent DOUBLE NOT NULL,
        avg_latency_ms DOUBLE NOT NULL,
        alarm_readings BIGINT NOT NULL,
        alarm_percent DOUBLE NOT NULL
    )
    """,
)

INSERT_RAW = "INSERT INTO raw_readings VALUES (?, ?, ?, ?, ?)"

# The alarm rule is the same as in streamwatch.py: packet loss >= 2%
INSERT_HOURLY = """
    INSERT INTO camera_health_hourly
    SELECT
        DATE_TRUNC('hour', recorded_at),
        camera_id,
        COUNT(*),
        AVG(packet_loss_percent),
        MAX(packet_loss_percent),
        AVG(latency_ms),
        SUM(CASE WHEN packet_loss_percent >= 2 THEN 1 ELSE 0 END),
        100.0 * SUM(CASE WHEN packet_loss_percent >= 2 THEN 1 ELSE 0 END) / COUNT(*)
    FROM raw_readings
    WHERE recorded_at >= ?
    GROUP BY DATE_TRUNC('hour', recorded_at), camera_id
"""


def snowflake_connection() -> Any:
    """Connect with key-pair authentication (no password to leak or expire)."""
    import snowflake.connector
    from cryptography.hazmat.primitives import serialization

    # The key is stored as one line of base64, the body of an unencrypted .p8 file
    key = serialization.load_der_private_key(
        base64.b64decode(os.environ["SNOWFLAKE_PRIVATE_KEY"]), password=None
    )
    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ.get("SNOWFLAKE_USER", "STREAMWATCH_PIPELINE"),
        private_key=key,
        role="STREAMWATCH_PIPELINE",
        warehouse="STREAMWATCH_WH",
        database="STREAMWATCH",
        schema="PUBLIC",
        paramstyle="qmark",
        autocommit=False,
    )


@contextmanager
def warehouse() -> Iterator[Any]:
    """Yield a cursor. Commit at the end, or roll everything back on an error."""
    if os.environ.get("SNOWFLAKE_ACCOUNT"):
        conn = snowflake_connection()
        cursor = conn.cursor()
    else:
        import duckdb

        conn = duckdb.connect(os.environ.get("DUCKDB_PATH", "warehouse.duckdb"))
        cursor = conn
    try:
        # Creating a table ends a Snowflake transaction, so do it first
        for statement in CREATE_TABLES:
            cursor.execute(statement)
        cursor.execute("BEGIN")
        yield cursor
        cursor.execute("COMMIT")
    except Exception:
        cursor.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def last_loaded_id(cursor: Any) -> int:
    """Return the highest reading id in the warehouse (0 when empty)."""
    cursor.execute("SELECT COALESCE(MAX(reading_id), 0) FROM raw_readings")
    return int(cursor.fetchone()[0])


def load_raw(cursor: Any, rows: list[Row]) -> None:
    """Append new readings."""
    if rows:
        cursor.executemany(INSERT_RAW, rows)


def rebuild_hourly(cursor: Any, since: datetime) -> int:
    """Recalculate every hour from ``since`` on; return the number of rows."""
    hour = since.replace(minute=0, second=0, microsecond=0)
    cursor.execute("DELETE FROM camera_health_hourly WHERE hour_utc >= ?", (hour,))
    cursor.execute(INSERT_HOURLY, (hour,))
    cursor.execute(
        "SELECT COUNT(*) FROM camera_health_hourly WHERE hour_utc >= ?", (hour,)
    )
    return int(cursor.fetchone()[0])
