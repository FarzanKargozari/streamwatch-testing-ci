"""Property-based tests with Hypothesis.

Instead of a few hand-picked examples, Hypothesis generates hundreds of inputs
and shrinks any failure to the smallest example. These tests found defects
D2, D3 and D4 (see TEST_PLAN.md).
"""

import json
import uuid

from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from streamwatch import ALARM_THRESHOLD_PERCENT, create_app
from tests.helpers import AUTH

# One app for all examples: much faster than one app per example. Each
# example uses its own stream id, so examples do not affect each other.
APP = create_app(":memory:")
CLIENT = TestClient(APP)

valid_loss = st.floats(min_value=0, max_value=100, allow_nan=False)
valid_latency = st.floats(min_value=0, max_value=1e6, allow_nan=False)
stream_ids = st.uuids().map(str)

SETTINGS = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


@SETTINGS
@given(stream_id=stream_ids, loss=valid_loss, latency=valid_latency)
def test_valid_reading_round_trips_exactly(stream_id, loss, latency):
    """Any valid reading is stored and read back unchanged."""
    response = CLIENT.post(
        f"/api/streams/{stream_id}/telemetry",
        headers=AUTH,
        json={"packet_loss_percent": loss, "latency_ms": latency},
    )
    assert response.status_code == 201
    assert response.json()["alarm"] is (loss >= ALARM_THRESHOLD_PERCENT)

    health = CLIENT.get(f"/api/streams/{stream_id}/health", headers=AUTH).json()
    assert health["packet_loss_percent"] == loss
    assert health["latency_ms"] == latency
    assert health["alarm"] is (loss >= ALARM_THRESHOLD_PERCENT)


@SETTINGS
@given(
    loss=st.one_of(
        st.floats(max_value=-1e-9, allow_nan=False),
        st.floats(min_value=100.000001, allow_nan=False),
    )
)
def test_out_of_range_loss_is_always_rejected(loss):
    response = CLIENT.post(
        "/api/streams/out-of-range/telemetry",
        headers={**AUTH, "content-type": "application/json"},
        # json.dumps writes inf as Infinity, which the API must also reject
        content=json.dumps({"packet_loss_percent": loss, "latency_ms": 1}),
    )
    assert response.status_code == 422


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20),
    lambda children: st.lists(children, max_size=4)
    | st.dictionaries(st.text(max_size=20), children, max_size=4),
    max_leaves=10,
)
bodies = json_values | st.fixed_dictionaries(
    {"packet_loss_percent": json_values, "latency_ms": json_values}
)


@SETTINGS
@given(body=bodies)
def test_any_json_body_never_causes_a_server_error(body):
    """Whatever a client sends, the API answers 201 or 422, never 5xx."""
    response = CLIENT.post(
        "/api/streams/fuzz/telemetry",
        headers={**AUTH, "content-type": "application/json"},
        content=json.dumps(body),
    )
    assert response.status_code in (201, 422)


@SETTINGS
@given(
    readings=st.lists(st.tuples(valid_loss, valid_latency), min_size=1, max_size=30),
)
def test_health_always_shows_the_last_reading(readings):
    # A brand-new stream every time, so earlier examples cannot leak in
    stream_id = str(uuid.uuid4())
    for loss, latency in readings:
        CLIENT.post(
            f"/api/streams/{stream_id}/telemetry",
            headers=AUTH,
            json={"packet_loss_percent": loss, "latency_ms": latency},
        )

    health = CLIENT.get(f"/api/streams/{stream_id}/health", headers=AUTH).json()
    history = CLIENT.get(
        f"/api/streams/{stream_id}/history?limit=200", headers=AUTH
    ).json()

    last_loss, last_latency = readings[-1]
    assert (health["packet_loss_percent"], health["latency_ms"]) == (
        last_loss,
        last_latency,
    )
    assert [(h["packet_loss_percent"], h["latency_ms"]) for h in history] == readings
