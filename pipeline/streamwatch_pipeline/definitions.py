"""Dagster assets, checks and schedule.

    PostgreSQL readings -> raw_readings -> camera_health_hourly

``raw_readings`` is incremental: each run loads only readings newer than the
last one in the warehouse, so a late or repeated run never loads data twice.
"""

import os
from datetime import UTC, datetime, timedelta

import psycopg
from dagster import (
    AssetCheckResult,
    AssetExecutionContext,
    AssetSelection,
    Backoff,
    Definitions,
    MaterializeResult,
    RetryPolicy,
    ScheduleDefinition,
    asset,
    asset_check,
    define_asset_job,
)

from streamwatch_pipeline.warehouse import (
    last_loaded_id,
    load_raw,
    rebuild_hourly,
    warehouse,
)

# Hours recalculated on each run. The pipeline runs every 12 hours, so two days
# still cover everything after a few missed runs.
REBUILD_HOURS = 48

RETRY = RetryPolicy(max_retries=2, delay=20, backoff=Backoff.EXPONENTIAL)


@asset(group_name="streamwatch", kinds={"postgres", "snowflake"}, retry_policy=RETRY)
def raw_readings(context: AssetExecutionContext) -> MaterializeResult:
    """Every camera reading, copied from the application database."""
    with warehouse() as cursor:
        after = last_loaded_id(cursor)
        with psycopg.connect(os.environ["SOURCE_DATABASE_URL"]) as source:
            rows = source.execute(
                "SELECT id, stream_id, packet_loss, latency_ms, "
                "recorded_at AT TIME ZONE 'UTC' FROM readings "
                "WHERE id > %s AND recorded_at IS NOT NULL ORDER BY id",
                (after,),
            ).fetchall()
        load_raw(cursor, rows)
    context.log.info("Loaded %d readings after id %d", len(rows), after)
    return MaterializeResult(metadata={"rows_loaded": len(rows), "after_id": after})


@asset(
    group_name="streamwatch",
    kinds={"snowflake"},
    deps=[raw_readings],
    retry_policy=RETRY,
)
def camera_health_hourly() -> MaterializeResult:
    """Packet loss, latency and alarm share per camera and hour (UTC)."""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=REBUILD_HOURS)
    with warehouse() as cursor:
        rows = rebuild_hourly(cursor, since)
    return MaterializeResult(metadata={"rows_rebuilt": rows})


@asset_check(asset=raw_readings, blocking=True)
def readings_are_unique() -> AssetCheckResult:
    """No reading was loaded twice."""
    with warehouse() as cursor:
        cursor.execute("SELECT COUNT(*) - COUNT(DISTINCT reading_id) FROM raw_readings")
        duplicates = int(cursor.fetchone()[0])
    return AssetCheckResult(passed=duplicates == 0, metadata={"duplicates": duplicates})


@asset_check(asset=raw_readings, blocking=True)
def readings_are_in_range() -> AssetCheckResult:
    """Packet loss is a percentage and latency is not negative."""
    with warehouse() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM raw_readings WHERE packet_loss_percent < 0 "
            "OR packet_loss_percent > 100 OR latency_ms < 0"
        )
        bad = int(cursor.fetchone()[0])
    return AssetCheckResult(passed=bad == 0, metadata={"out_of_range": bad})


hourly_job = define_asset_job("hourly_camera_health", selection=AssetSelection.all())

defs = Definitions(
    assets=[raw_readings, camera_health_hourly],
    asset_checks=[readings_are_unique, readings_are_in_range],
    jobs=[hourly_job],
    schedules=[ScheduleDefinition(job=hourly_job, cron_schedule="7 1,13 * * *")],
)
