"""Send realistic telemetry for several cameras, so the dashboard has data.

Most of the time each camera is healthy (low packet loss). Now and then a
camera has a "bad patch" with high packet loss and latency for a few seconds,
which raises an alarm on the dashboard, and then recovers.

Usage:
    python scripts/simulate_cameras.py                       # 6 cameras, local app
    python scripts/simulate_cameras.py --cameras 8 --url http://localhost:8001
    python scripts/simulate_cameras.py --seconds 60          # stop after 60 s

Only the Python standard library is used.
"""

import argparse
import json
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

API_KEY = "training-key"  # demo key, same as in the README


def send(
    url: str,
    camera: str,
    loss: float,
    latency: float,
    opener: Callable[..., Any] = urllib.request.urlopen,
    retries: int = 1,
) -> bool:
    """Post one reading, retrying on network errors.

    Returns True if the API accepted the reading. Errors are printed, never
    raised, so one bad request cannot stop the simulation.
    """
    body = json.dumps({"packet_loss_percent": loss, "latency_ms": latency}).encode()
    request = urllib.request.Request(
        f"{url}/api/streams/{camera}/telemetry",
        data=body,
        headers={"Content-Type": "application/json", "x-api-key": API_KEY},
        method="POST",
    )
    for attempt in range(retries + 1):
        try:
            with opener(request, timeout=5):
                return True
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == retries:
                print(f"{camera}: could not send ({error})")
    return False


def next_reading(rng: random.Random, bad_ticks_left: int) -> tuple[float, float, int]:
    """Return (packet loss, latency, bad ticks left) for the next reading.

    A healthy camera has low loss. Now and then a "bad patch" of 3 to 8
    readings starts, with packet loss above the 2% alarm threshold.
    """
    if bad_ticks_left == 0 and rng.random() < 0.04:
        bad_ticks_left = rng.randint(3, 8)

    if bad_ticks_left > 0:
        loss = round(rng.uniform(2.2, 9.0), 1)
        latency = float(round(rng.uniform(120, 400)))
        return loss, latency, bad_ticks_left - 1

    loss = round(min(1.9, max(0.0, rng.gauss(0.5, 0.35))), 1)
    latency = float(round(max(5.0, rng.gauss(25, 8))))
    return loss, latency, 0


def main() -> None:
    """Run the simulation loop."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--cameras", type=int, default=6)
    parser.add_argument("--interval", type=float, default=1.0, help="seconds")
    parser.add_argument("--seconds", type=float, default=0, help="0 = run forever")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    cameras = [f"camera-{i}" for i in range(1, args.cameras + 1)]
    bad_ticks_left = dict.fromkeys(cameras, 0)
    end = time.monotonic() + args.seconds if args.seconds else None

    print(f"Sending telemetry for {len(cameras)} cameras to {args.url} (Ctrl+C stops)")
    try:
        while end is None or time.monotonic() < end:
            for camera in cameras:
                loss, latency, bad_ticks_left[camera] = next_reading(
                    rng, bad_ticks_left[camera]
                )
                send(args.url, camera, loss, latency)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
