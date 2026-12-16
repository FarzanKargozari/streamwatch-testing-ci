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

API_KEY = "training-key"  # demo key, same as in the README


def send(url: str, camera: str, loss: float, latency: float) -> None:
    """Post one reading. Network errors are printed, not raised."""
    body = json.dumps({"packet_loss_percent": loss, "latency_ms": latency}).encode()
    request = urllib.request.Request(
        f"{url}/api/streams/{camera}/telemetry",
        data=body,
        headers={"Content-Type": "application/json", "x-api-key": API_KEY},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5):
            pass
    except (urllib.error.URLError, TimeoutError) as error:
        print(f"{camera}: could not send ({error})")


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
                # Sometimes start a bad patch that lasts 3 to 8 readings
                if bad_ticks_left[camera] == 0 and rng.random() < 0.04:
                    bad_ticks_left[camera] = rng.randint(3, 8)

                if bad_ticks_left[camera] > 0:
                    bad_ticks_left[camera] -= 1
                    loss = round(rng.uniform(2.2, 9.0), 1)
                    latency = round(rng.uniform(120, 400))
                else:
                    loss = round(max(0.0, rng.gauss(0.5, 0.35)), 1)
                    latency = round(max(5.0, rng.gauss(25, 8)))

                send(args.url, camera, loss, latency)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
