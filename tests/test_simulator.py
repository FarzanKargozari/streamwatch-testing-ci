"""Tests for scripts/simulate_cameras.py: retries and realistic readings.

The network is replaced with a mock, so these tests check our retry logic,
not the mock library.
"""

import json
import random
import urllib.error
from unittest.mock import MagicMock

import pytest
import simulate_cameras
from simulate_cameras import next_reading, send


def opener_with(*outcomes):
    """A fake ``urlopen`` that raises or succeeds in the given order."""
    opener = MagicMock()
    opener.side_effect = [
        outcome if isinstance(outcome, Exception) else MagicMock()
        for outcome in outcomes
    ]
    return opener


def test_send_posts_the_reading_with_api_key():
    opener = opener_with("ok")

    assert send("http://api", "camera-1", 3.5, 40, opener=opener) is True

    request = opener.call_args.args[0]
    assert request.full_url == "http://api/api/streams/camera-1/telemetry"
    assert request.get_method() == "POST"
    assert request.headers["X-api-key"] == "training-key"
    assert json.loads(request.data) == {"packet_loss_percent": 3.5, "latency_ms": 40}


def test_send_retries_once_after_a_timeout():
    opener = opener_with(TimeoutError("slow"), "ok")

    assert send("http://api", "camera-1", 1, 10, opener=opener) is True
    assert opener.call_count == 2


def test_send_gives_up_after_retries_without_raising(capsys):
    opener = opener_with(
        urllib.error.URLError("down"), urllib.error.URLError("still down")
    )

    assert send("http://api", "camera-1", 1, 10, opener=opener) is False
    assert opener.call_count == 2
    assert "camera-1: could not send" in capsys.readouterr().out


def test_send_does_not_retry_other_errors():
    opener = opener_with(ValueError("bug"))

    with pytest.raises(ValueError):
        send("http://api", "camera-1", 1, 10, opener=opener)
    assert opener.call_count == 1


def test_healthy_readings_never_raise_an_alarm():
    rng = random.Random(1)
    readings = [next_reading(rng, 0) for _ in range(5000)]

    healthy = [loss for loss, _, ticks_left in readings if ticks_left == 0]
    assert healthy
    assert max(healthy) < 2
    assert all(latency >= 5 for _, latency, _ in readings)


def test_bad_patch_readings_always_raise_an_alarm():
    rng = random.Random(2)
    loss, latency, ticks_left = next_reading(rng, bad_ticks_left=4)

    assert loss >= 2.2
    assert latency >= 120
    assert ticks_left == 3


def test_same_seed_gives_same_readings():
    first = [next_reading(random.Random(7), 0) for _ in range(20)]
    second = [next_reading(random.Random(7), 0) for _ in range(20)]

    assert first == second


def test_main_sends_for_every_camera_until_time_is_up(monkeypatch):
    sent = []
    monkeypatch.setattr(simulate_cameras, "send", lambda *args: sent.append(args))
    monkeypatch.setattr(
        "sys.argv",
        [
            "simulate_cameras.py",
            "--cameras",
            "3",
            "--seconds",
            "0.05",
            "--interval",
            "0.01",
            "--seed",
            "1",
        ],
    )

    simulate_cameras.main()

    cameras = {args[1] for args in sent}
    assert cameras == {"camera-1", "camera-2", "camera-3"}
    assert all(args[0] == "http://localhost:8000" for args in sent)


def test_main_stops_cleanly_on_ctrl_c(monkeypatch, capsys):
    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(simulate_cameras, "send", interrupt)
    monkeypatch.setattr("sys.argv", ["simulate_cameras.py"])

    simulate_cameras.main()

    assert "Stopped." in capsys.readouterr().out
