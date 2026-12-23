"""Keep Snowflake use low. Run as a script before and after the Dagster job.

python -m streamwatch_pipeline.cost check    # prints new_data=true or false
python -m streamwatch_pipeline.cost suspend  # stops the warehouse now
"""

import os
import sys

import psycopg

from streamwatch_pipeline.warehouse import snowflake_connection

# The pipeline runs every 12 hours. If the newest reading is older than this,
# an earlier run has already copied everything, even if one run was missed.
NEW_DATA_HOURS = 26


def has_new_data() -> bool:
    """Look in PostgreSQL only, so an idle day costs no Snowflake credits."""
    with psycopg.connect(os.environ["SOURCE_DATABASE_URL"]) as source:
        row = source.execute(
            "SELECT EXISTS (SELECT 1 FROM readings "
            "WHERE recorded_at > now() - make_interval(hours => %s))",
            (NEW_DATA_HOURS,),
        ).fetchone()
    return bool(row and row[0])


def suspend_warehouse() -> None:
    """Stop the warehouse instead of waiting for its 60-second auto-suspend."""
    import snowflake.connector

    with snowflake_connection() as conn:
        try:
            conn.cursor().execute("ALTER WAREHOUSE STREAMWATCH_WH SUSPEND")
        except snowflake.connector.errors.ProgrammingError as error:
            if error.errno != 90064:  # already suspended
                raise


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        print(f"new_data={str(has_new_data()).lower()}")
    elif sys.argv[1:] == ["suspend"]:
        suspend_warehouse()
        print("Warehouse suspended")
    else:
        sys.exit(__doc__)
