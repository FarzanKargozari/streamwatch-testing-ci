"""Smoke check after a Locust run: every camera must have healthy data.

Usage (with the app running on port 8000 and after the Locust test):
    python scripts/verify_cameras.py
"""

import httpx

BASE_URL = "http://127.0.0.1:8000"
HEADERS = {"x-api-key": "training-key"}


def main() -> None:
    """Check the latest reading for camera-1 to camera-5."""
    for i in range(1, 6):
        camera_id = f"camera-{i}"

        response = httpx.get(
            f"{BASE_URL}/api/streams/{camera_id}/health",
            headers=HEADERS,
            timeout=5,
        )

        assert response.status_code == 200, f"{camera_id}: HTTP {response.status_code}"

        data = response.json()

        assert data["stream_id"] == camera_id
        assert data["packet_loss_percent"] == 1
        assert data["latency_ms"] == 10
        assert data["alarm"] is False

        print(f"{camera_id}: PASS")

    print("All five cameras verified!")


if __name__ == "__main__":
    main()
