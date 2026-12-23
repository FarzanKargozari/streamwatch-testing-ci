#!/usr/bin/env bash
# Back up a PostgreSQL database, then prove the backup works by restoring it.
#
# Usage: SOURCE_URL=... CHECK_URL=... bash scripts/backup_db.sh backup.dump
#
# SOURCE_URL  database to back up (it is only read)
# CHECK_URL   empty throwaway database; the backup is restored into it
#
# Needs Docker. PostgreSQL tools run from the official image, so the client
# version always matches the server (18).

set -euo pipefail

out="${1:?Usage: $0 output-file}"
: "${SOURCE_URL:?SOURCE_URL is not set}"
: "${CHECK_URL:?CHECK_URL is not set}"

# URLs are passed as environment variables, so passwords stay out of the
# process list and the logs
pg() { docker run --rm -i --network host -e SOURCE_URL -e CHECK_URL postgres:18-alpine sh -c "$1"; }
export SOURCE_URL CHECK_URL

pg 'pg_dump --format=custom --no-owner --no-privileges "$SOURCE_URL"' > "$out"
pg 'pg_restore --exit-on-error --no-owner --no-privileges -d "$CHECK_URL"' < "$out"

rows="$(pg 'psql "$CHECK_URL" -v ON_ERROR_STOP=1 -tAc "SELECT COUNT(*) FROM readings"' < /dev/null)"
echo "Backup OK: $rows readings restored from $(wc -c < "$out") bytes"
