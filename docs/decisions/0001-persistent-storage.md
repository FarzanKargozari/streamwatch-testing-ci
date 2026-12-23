# 0001: Persistent storage (SQLite file vs PostgreSQL)

**Status:** accepted, December 2026

## Problem

StreamWatch kept every reading in an in-memory SQLite database. Any restart,
crash or redeploy wiped all telemetry, so a camera's health history was gone
exactly when someone would want to look at it.

## Options

| Option | Good | Bad |
|---|---|---|
| SQLite file on a Docker volume | No extra service, very simple, fast | Needs a persistent disk; one writer at a time |
| PostgreSQL | Separate managed service, survives app redeploys, many writers | One more service to run and pay for |

Both are now supported. The `STREAMWATCH_DB` environment variable picks one:
a file path for SQLite, or a `postgresql://` URL. Without it a SQLite file is
used, so data is kept by default. (Until version 1.6.0 the default was
in-memory.) Tests ask for `:memory:` explicitly.

## How they were tested

[`scripts/crash_test.sh`](../../scripts/crash_test.sh) runs a 40-second Locust
load test with 20 users, then **hard-kills the API container** (`docker kill`,
like a power cut) after 15 seconds, starts it again and measures how long it
takes to answer. At the end it compares:

- **accepted:** requests Locust saw succeed (HTTP 201)
- **stored:** new rows in the database (from `GET /api/stats`)

A reading only counts as accepted after it is committed, so any accepted
reading that is missing is real data loss. Stored can be slightly higher than
accepted: a request cut off by the kill may already have been saved.

The test fails if anything is lost or the restart takes longer than 10 seconds.
It runs in CI for both databases on every push.

## Results (local run, Docker Desktop on a laptop)

| Storage | Accepted | Stored | Lost | Restart |
|---|---:|---:|---:|---:|
| SQLite file on a volume | 486 | 492 | **0** | 0.99 s |
| PostgreSQL 17 | 492 | 502 | **0** | 1.70 s |

Both are safe against a crash. The choice comes down to where the service runs.

## Decision

**Use PostgreSQL for the hosted demo.** The demo runs on Render's free plan,
and free web services there have no persistent disk: a SQLite file would be
wiped on every redeploy or restart, the same problem as before. A free Render
PostgreSQL database keeps data across redeploys, but it expires after 30 days,
so take a backup (`pg_dump`) before then or move to a paid plan.

To switch the live demo over, create a Render PostgreSQL database and set
`STREAMWATCH_DB` on the web service to its internal URL. Until then the live
demo uses a SQLite file that Render wipes on every restart or redeploy.

**Use SQLite on a volume** for local runs and single-server setups, where a
persistent disk is available and one less service is simpler.

(Render plan limits were checked in December 2026 and can change.)
