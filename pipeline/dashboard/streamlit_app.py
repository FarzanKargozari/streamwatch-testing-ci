"""Camera health dashboard on the hourly summary table.

Runs in Snowflake (Streamlit in Snowflake). Without Snowflake it reads the
DuckDB file of a local pipeline run: ``streamlit run dashboard/streamlit_app.py``
"""

import os

import altair as alt
import pandas as pd
import streamlit as st

ALARM_THRESHOLD = 2  # percent packet loss, same rule as streamwatch.py
BLUE = "#257de0"
GRAY = "#808080"

QUERY = """
    SELECT hour_utc, camera_id, readings, avg_packet_loss_percent,
           max_packet_loss_percent, avg_latency_ms, alarm_readings
    FROM camera_health_hourly
"""

RANGES = {"Last 24 hours": 24, "Last 7 days": 24 * 7, "All data": None}


@st.cache_data(ttl=600)
def load() -> pd.DataFrame:
    """Read the summary table. Cached, so clicks do not run new queries."""
    try:
        from snowflake.snowpark.context import get_active_session

        data = get_active_session().sql(QUERY).to_pandas()
    except Exception:
        import duckdb

        path = os.environ.get("DUCKDB_PATH", "warehouse.duckdb")
        with duckdb.connect(path, read_only=True) as conn:
            data = conn.execute(QUERY).df()
    data.columns = [name.lower() for name in data.columns]
    data["hour_utc"] = pd.to_datetime(data["hour_utc"])
    # Snowflake returns small counts as int8, which overflows in sums below
    counts = ["readings", "alarm_readings"]
    data[counts] = data[counts].astype("int64")
    return data


def summarize(data: pd.DataFrame, by: str) -> pd.DataFrame:
    """Combine hours or cameras. Averages are weighted by number of readings."""
    data = data.assign(
        loss_sum=data["avg_packet_loss_percent"] * data["readings"],
        latency_sum=data["avg_latency_ms"] * data["readings"],
    )
    total = data.groupby(by, as_index=False).agg(
        readings=("readings", "sum"),
        alarm_readings=("alarm_readings", "sum"),
        max_loss=("max_packet_loss_percent", "max"),
        loss_sum=("loss_sum", "sum"),
        latency_sum=("latency_sum", "sum"),
    )
    total["alarm_percent"] = 100 * total["alarm_readings"] / total["readings"]
    total["avg_loss"] = total["loss_sum"] / total["readings"]
    total["avg_latency"] = total["latency_sum"] / total["readings"]
    return total.drop(columns=["loss_sum", "latency_sum"])


def camera_chart(cameras: pd.DataFrame) -> alt.LayerChart:
    """Bars: share of readings in alarm, worst camera first."""
    base = alt.Chart(cameras).encode(
        y=alt.Y("camera_id:N", sort="-x", title=None),
        x=alt.X("alarm_percent:Q", title="Readings in alarm (%)"),
        tooltip=[
            alt.Tooltip("camera_id:N", title="Camera"),
            alt.Tooltip("alarm_percent:Q", title="In alarm (%)", format=".1f"),
            alt.Tooltip("avg_loss:Q", title="Average packet loss (%)", format=".2f"),
            alt.Tooltip("max_loss:Q", title="Highest packet loss (%)", format=".1f"),
            alt.Tooltip("avg_latency:Q", title="Average latency (ms)", format=".0f"),
        ],
    )
    bars = base.mark_bar(color=BLUE, height=14, cornerRadiusEnd=4)
    labels = base.mark_text(align="left", dx=5, color=GRAY).encode(
        text=alt.Text("alarm_percent:Q", format=".0f")
    )
    return (bars + labels).properties(width="container", height=alt.Step(22))


def hourly_chart(hours: pd.DataFrame) -> alt.LayerChart:
    """Line: average packet loss of all cameras, with the alarm threshold."""
    line = (
        alt.Chart(hours)
        .mark_line(
            color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=64, color=BLUE)
        )
        .encode(
            x=alt.X(
                "hour_utc:T", title="Hour (UTC)", axis=alt.Axis(format="%b %d %H:%M")
            ),
            y=alt.Y("avg_loss:Q", title="Average packet loss (%)"),
            tooltip=[
                alt.Tooltip("hour_utc:T", title="Hour (UTC)", format="%b %d %H:%M"),
                alt.Tooltip("avg_loss:Q", title="Average loss (%)", format=".2f"),
                alt.Tooltip("readings:Q", title="Readings", format=","),
            ],
        )
    )
    limit = alt.Chart(pd.DataFrame({"y": [ALARM_THRESHOLD]}))
    rule = limit.mark_rule(color=GRAY, strokeDash=[6, 4], strokeWidth=1.5).encode(
        y="y:Q"
    )
    name = limit.mark_text(align="left", dy=-8, color=GRAY).encode(
        y="y:Q", x=alt.value(4), text=alt.value(f"Alarm at {ALARM_THRESHOLD}%")
    )
    return (rule + line + name).properties(width="container", height=260)


def main() -> None:
    """Draw the page."""
    st.set_page_config(page_title="StreamWatch camera health", layout="wide")
    st.title("StreamWatch camera health")
    st.caption(
        "Hourly summary from Snowflake. Cameras named camera-1, camera-2, ... are "
        "simulated, the others are real Ontario 511 traffic cameras."
    )

    data = load()
    if data.empty:
        st.info("No data yet. The pipeline fills this table every hour.")
        return

    hours_back = RANGES[st.selectbox("Period", list(RANGES))]
    if hours_back:
        newest = data["hour_utc"].max()
        data = data[data["hour_utc"] > newest - pd.Timedelta(hours=hours_back)]

    cameras = summarize(data, "camera_id").sort_values("alarm_percent", ascending=False)
    worst = cameras.iloc[0]
    in_alarm = 100 * data["alarm_readings"].sum() / data["readings"].sum()

    tiles = st.columns(4)
    tiles[0].metric("Cameras", len(cameras))
    tiles[1].metric("Readings", f"{data['readings'].sum():,}")
    tiles[2].metric("Readings in alarm", f"{in_alarm:.1f}%")
    tiles[3].metric("Most alarms", worst["camera_id"])

    left, right = st.columns(2)
    with left:
        st.subheader("Which cameras have the most alarms?")
        st.altair_chart(camera_chart(cameras))
    with right:
        st.subheader("How is packet loss over time?")
        st.altair_chart(hourly_chart(summarize(data, "hour_utc")))
        st.subheader("All cameras")
        st.dataframe(cameras.round(2), hide_index=True)


main()
