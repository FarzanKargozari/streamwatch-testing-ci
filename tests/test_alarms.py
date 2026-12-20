"""Business rule: packet loss of 2% or more raises an alarm.

Boundary value analysis around the 2% threshold, plus the edges of the
valid range (0 and 100).
"""

import logging

import pytest

from tests.helpers import AUTH


@pytest.mark.parametrize(
    ("loss", "expected_alarm"),
    [
        (0, False),
        (1.5, False),
        (1.99, False),
        (1.999999, False),
        (2, True),
        (2.000001, True),
        (3, True),
        (100, True),
    ],
)
def test_alarm_threshold_boundaries(client, post, loss, expected_alarm):
    response = post("camera-1", loss=loss)

    assert response.status_code == 201
    assert response.json()["alarm"] is expected_alarm

    health = client.get("/api/streams/camera-1/health", headers=AUTH).json()
    assert health["alarm"] is expected_alarm


def test_alarm_clears_when_packet_loss_recovers(client, post):
    post("camera-1", loss=5)
    post("camera-1", loss=0.2)

    health = client.get("/api/streams/camera-1/health", headers=AUTH).json()

    assert health["alarm"] is False


def test_alarm_is_logged_as_warning(post, caplog):
    with caplog.at_level(logging.WARNING, logger="streamwatch"):
        post("camera-7", loss=3)

    assert "Alarm for stream camera-7: 3.0% packet loss" in caplog.text


def test_healthy_reading_is_not_logged(post, caplog):
    with caplog.at_level(logging.WARNING, logger="streamwatch"):
        post("camera-7", loss=1)

    assert caplog.text == ""
