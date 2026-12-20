"""Concurrency: parallel requests must not fail or lose data.

Regression tests for defect D1 (SQLite "cannot start a transaction within a
transaction" under parallel requests), fixed with a lock around every query.
"""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from streamwatch import create_app
from tests.helpers import AUTH

CAMERAS = [f"camera-{i}" for i in range(5)]
BATCHES = 20


def test_parallel_requests_on_one_app_store_every_reading(post, client):
    with ThreadPoolExecutor(max_workers=len(CAMERAS)) as pool:
        for _ in range(BATCHES):
            codes = list(pool.map(lambda cam: post(cam, loss=1).status_code, CAMERAS))
            assert codes == [201] * len(CAMERAS)

    stats = client.get("/api/stats", headers=AUTH).json()
    assert stats == {"readings": BATCHES * len(CAMERAS), "streams": len(CAMERAS)}

    for camera in CAMERAS:
        history = client.get(
            f"/api/streams/{camera}/history?limit=200", headers=AUTH
        ).json()
        assert len(history) == BATCHES


def test_parallel_reads_and_writes_do_not_error(post, client):
    def write(i):
        return post(f"camera-{i % 5}", loss=i % 4).status_code

    def read(i):
        return client.get("/api/streams", headers=AUTH).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        writes = pool.map(write, range(100))
        reads = pool.map(read, range(100))
        assert set(writes) == {201}
        assert set(reads) == {200}


def test_separate_apps_do_not_share_data():
    def one_app(camera):
        app = create_app(":memory:")
        try:
            with TestClient(app) as client:
                client.post(
                    f"/api/streams/{camera}/telemetry",
                    headers=AUTH,
                    json={"packet_loss_percent": 1, "latency_ms": 10},
                )
                return client.get("/api/stats", headers=AUTH).json()
        finally:
            app.state.db.close()

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(one_app, CAMERAS))

    assert results == [{"readings": 1, "streams": 1}] * len(CAMERAS)
