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

# Demo mode names its cameras like this. All other cameras are real.
SIMULATED = r"camera-\d+"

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


def camera_chart(cameras: pd.DataFrame, field: str, title: str) -> alt.LayerChart:
    """Bars: one number per camera, highest first."""
    base = alt.Chart(cameras).encode(
        y=alt.Y("camera_id:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260)),
        x=alt.X(f"{field}:Q", title=title),
        tooltip=[
            alt.Tooltip("camera_id:N", title="Camera"),
            alt.Tooltip(f"{field}:Q", title=title, format=",.1f"),
            alt.Tooltip("readings:Q", title="Readings", format=","),
        ],
    )
    bars = base.mark_bar(color=BLUE, height=14, cornerRadiusEnd=4)
    labels = base.mark_text(align="left", dx=5, color=GRAY).encode(
        text=alt.Text(f"{field}:Q", format=",.0f")
    )
    return (bars + labels).properties(width="container", height=alt.Step(22))


def hourly_chart(
    hours: pd.DataFrame, field: str, title: str, limit: float | None = None
) -> alt.LayerChart:
    """Line: one number per hour for all cameras, with an optional limit."""
    chart = (
        alt.Chart(hours)
        .mark_line(
            color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(size=64, color=BLUE)
        )
        .encode(
            x=alt.X(
                "hour_utc:T", title="Hour (UTC)", axis=alt.Axis(format="%b %d %H:%M")
            ),
            y=alt.Y(f"{field}:Q", title=title),
            tooltip=[
                alt.Tooltip("hour_utc:T", title="Hour (UTC)", format="%b %d %H:%M"),
                alt.Tooltip(f"{field}:Q", title=title, format=",.2f"),
                alt.Tooltip("readings:Q", title="Readings", format=","),
            ],
        )
    )
    if limit is not None:
        base = alt.Chart(pd.DataFrame({"y": [limit]}))
        rule = base.mark_rule(color=GRAY, strokeDash=[6, 4], strokeWidth=1.5)
        name = base.mark_text(align="left", dy=-8, color=GRAY)
        chart = (
            rule.encode(y="y:Q")
            + chart
            + name.encode(y="y:Q", x=alt.value(4), text=alt.value(f"Alarm at {limit}%"))
        )
    return chart.properties(width="container", height=260)


def choose_kind(data: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """Return the real or the simulated cameras, and whether they are real.

    Mixing them would hide the real ones: the simulator raises far more alarms
    and stores 300 times as many readings.
    """
    simulated = data["camera_id"].str.fullmatch(SIMULATED)
    real = not simulated.all()
    if real and simulated.any():
        kinds = ["Real cameras", "Simulated cameras"]
        real = st.radio("Cameras", kinds, horizontal=True) == kinds[0]
    return data[~simulated if real else simulated], real


def main() -> None:
    """Draw the page."""
    st.set_page_config(page_title="StreamWatch camera health", layout="wide")
    st.title("StreamWatch camera health")
    data = load()
    if data.empty:
        st.info("No data yet. The pipeline fills this table every hour.")
        return

    data, real = choose_kind(data)
    if real:
        st.caption(
            "Hourly summary from Snowflake. Real traffic cameras, data: Ontario 511, "
            "Open Government Licence – Ontario."
        )
    else:
        st.caption("Hourly summary from Snowflake. The camera data is simulated.")

    hours_back = RANGES[st.selectbox("Period", list(RANGES))]
    if hours_back:
        newest = data["hour_utc"].max()
        data = data[data["hour_utc"] > newest - pd.Timedelta(hours=hours_back)]

    order = "avg_latency" if real else "alarm_percent"
    cameras = summarize(data, "camera_id").sort_values(order, ascending=False)
    hours = summarize(data, "hour_utc")
    in_alarm = 100 * data["alarm_readings"].sum() / data["readings"].sum()

    tiles = st.columns(4)
    tiles[0].metric("Cameras", len(cameras))
    tiles[1].metric("Readings", f"{data['readings'].sum():,}")
    tiles[2].metric("Readings in alarm", f"{in_alarm:.1f}%")
    tiles[3].metric(
        "Slowest camera" if real else "Most alarms", cameras.iloc[0]["camera_id"]
    )

    left, right = st.columns(2)
    if real:
        # Real cameras rarely fail, so their speed says more than their alarms
        title = "Average response time (ms)"
        with left:
            st.subheader("Which cameras answer slowest?")
            st.altair_chart(camera_chart(cameras, order, title))
        with right:
            st.subheader("How fast do cameras answer over time?")
            st.altair_chart(hourly_chart(hours, order, title))
    else:
        with left:
            st.subheader("Which cameras have the most alarms?")
            st.altair_chart(camera_chart(cameras, order, "Readings in alarm (%)"))
        with right:
            st.subheader("How is packet loss over time?")
            title = "Average packet loss (%)"
            st.altair_chart(hourly_chart(hours, "avg_loss", title, ALARM_THRESHOLD))
    with right:
        st.subheader("All cameras")
        st.dataframe(cameras.round(2), hide_index=True)


main()
