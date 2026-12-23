"""Real cameras from Ontario 511. No test talks to the real site."""

import json
import logging
import time
from threading import Event

import pytest
from fastapi.testclient import TestClient

import ontario
from ontario import Camera, OntarioFeed, choose_cameras
from streamwatch import create_app
from tests.helpers import API_KEY, AUTH

KEY = "secret-511-key"


def listed(camera_id: int, **changes) -> dict:
    """Return one camera as Ontario 511 lists it."""
    view = {
        "Id": camera_id,
        "Url": f"https://511on.ca/map/Cctv/{camera_id}",
        "Status": "Enabled",
        "Description": "",
    }
    view.update(changes.pop("view", {}))
    return {
        "Id": camera_id,
        "Roadway": "QEW",
        "Location": f"QEW at Exit {camera_id}",
        "Views": [view],
    } | changes


class FakeSite:
    """Answers like Ontario 511, with a clock the test controls."""

    def __init__(self, cameras: int = 2) -> None:
        self.listing = [listed(i) for i in range(1, cameras + 1)]
        self.now = 1000.0
        self.takes = 0.2
        self.picture = b"picture 1"
        self.content_type = "image/jpeg"
        self.error: OSError | None = None
        self.asked: list[str] = []

    def fetch(self, url: str) -> tuple[str, bytes]:
        self.asked.append(url)
        self.now += self.takes
        if self.error:
            raise self.error
        if url.startswith(ontario.CAMERAS_URL):
            return "application/json", json.dumps(self.listing).encode()
        return self.content_type, self.picture

    def clock(self) -> float:
        return self.now


@pytest.fixture
def site() -> FakeSite:
    return FakeSite()


@pytest.fixture
def stored() -> list[tuple[str, float, float]]:
    return []


@pytest.fixture
def feed(site, stored) -> OntarioFeed:
    feed = OntarioFeed(
        KEY, lambda *r: stored.append(r), fetch=site.fetch, clock=site.clock
    )
    feed.load()
    return feed


def first(feed: OntarioFeed) -> Camera:
    return next(iter(feed.cameras.values()))


# Choosing cameras


def test_choice_stays_the_same_when_other_cameras_are_added():
    before = {c.name for c in choose_cameras([listed(i) for i in range(100)])}
    after = {c.name for c in choose_cameras([listed(i) for i in range(103)])}
    assert len(before) == len(after) == ontario.CAMERA_COUNT
    assert len(before & after) >= ontario.CAMERA_COUNT - 3


@pytest.mark.parametrize(
    "camera",
    [
        listed(1, view={"Status": "Disabled"}),
        listed(1, view={"Url": "http://511on.ca/map/Cctv/1"}),
        listed(1, view={"Url": "https://example.com/camera.jpg"}),
        listed(1, view={"Url": None}),
        listed(1, Views=None),
    ],
    ids=["disabled", "not https", "other site", "no address", "no views"],
)
def test_unusable_cameras_are_skipped(camera):
    assert choose_cameras([camera]) == []


def test_camera_names_are_unique_and_safe_in_the_api_path():
    same = [listed(i, Location="Hwy 401 / Hwy 404") for i in (1, 2)]
    names = [c.name for c in choose_cameras(same)]
    assert len(set(names)) == 2
    assert all(n.startswith("Hwy 401 - Hwy 404") and "/" not in n for n in names)


# Checking one camera


def test_check_stores_response_time_and_no_failures(feed, stored):
    feed.check(first(feed))
    assert stored == [(first(feed).name, 0.0, 200.0)]


@pytest.mark.parametrize("problem", ["timeout", "web page", "empty"])
def test_bad_answers_count_as_failed_checks(feed, site, stored, problem):
    feed.check(first(feed))
    if problem == "timeout":
        site.error = TimeoutError()
    elif problem == "web page":
        site.content_type = "text/html"
    else:
        site.picture = b""
    feed.check(first(feed))
    assert stored[-1][1] == 50.0


def test_only_the_last_half_hour_counts(feed, site, stored):
    site.error = TimeoutError()
    feed.check(first(feed))
    site.error = None
    for _ in range(ontario.CHECKS_IN_WINDOW):
        feed.check(first(feed))
    assert stored[-2][1] == pytest.approx(16.7)
    assert stored[-1][1] == 0.0


def test_picture_age_grows_until_the_picture_changes(feed, site):
    camera = first(feed)
    assert feed.picture_age(camera.name) is None
    feed.check(camera)
    site.now += 3600
    feed.check(camera)
    assert feed.picture_age(camera.name) == pytest.approx(3600.2)

    site.picture = b"picture 2"
    feed.check(camera)
    assert feed.picture_age(camera.name) == 0
    assert feed.picture_age("unknown") is None


# The background loop


def wait_until(condition, timeout: float = 5) -> None:
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        time.sleep(0.02)
    assert condition()


def test_loop_retries_the_list_and_never_logs_the_key(site, monkeypatch, caplog):
    monkeypatch.setattr(ontario, "RETRY_SECONDS", 0)
    stop = Event()
    site.listing, good = [], site.listing

    def fetch(url: str) -> tuple[str, bytes]:
        if len(site.asked) == 1:
            site.error = OSError(f"cannot open {url}")
        if len(site.asked) == 2:
            site.error, site.listing = None, good
        return site.fetch(url)

    with caplog.at_level(logging.INFO):
        OntarioFeed(KEY, lambda *_: stop.set(), fetch=fetch).run(stop)

    assert "ValueError" in caplog.text and "OSError" in caplog.text
    assert "Checking 2 Ontario 511 cameras" in caplog.text
    assert KEY not in caplog.text


def test_loop_survives_a_storage_error(site, monkeypatch, caplog):
    monkeypatch.setattr(ontario, "ROUND_SECONDS", 0)
    stop, calls = Event(), []

    def store(*reading) -> None:
        calls.append(reading)
        if len(calls) == 1:
            raise RuntimeError("database is away")
        stop.set()

    OntarioFeed(KEY, store, fetch=site.fetch).run(stop)
    assert len(calls) == 2
    assert "was not stored" in caplog.text


def test_loop_does_nothing_after_the_server_stopped(feed, site):
    asked = len(site.asked)
    stop = Event()
    stop.set()
    feed.run(stop)
    assert len(site.asked) == asked


def test_loop_keeps_to_the_request_limit_of_the_site():
    per_minute = 60 / (ontario.ROUND_SECONDS / ontario.CAMERA_COUNT)
    assert per_minute < 10


def test_fetch_reads_type_and_body(monkeypatch):
    class Response:
        headers = type("H", (), {"get_content_type": lambda _: "image/png"})()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, limit):
            assert limit == ontario.MAX_PICTURE_BYTES
            return b"png"

    def urlopen(request, timeout):
        assert request.get_header("User-agent") == ontario.USER_AGENT
        assert timeout == ontario.TIMEOUT_SECONDS
        return Response()

    monkeypatch.setattr(ontario.urllib.request, "urlopen", urlopen)
    assert ontario.fetch("https://511on.ca/x") == ("image/png", b"png")


# In the app


def test_app_shows_real_cameras_instead_of_simulated_ones(site, monkeypatch):
    monkeypatch.setattr(ontario, "ROUND_SECONDS", 0.02)
    monkeypatch.setenv("STREAMWATCH_DEMO_CAMERAS", "3")
    app = create_app(":memory:", api_key=API_KEY, ontario_key=KEY)
    app.state.ontario.fetch = site.fetch
    app.state.store_reading("camera-1", 1, 20)  # left over from demo mode

    with TestClient(app) as client:

        def streams() -> list[dict]:
            return client.get("/api/streams", headers=AUTH).json()

        wait_until(lambda: len(streams()) == 2)
        assert {s["stream_id"] for s in streams()} == {
            "QEW at Exit 1",
            "QEW at Exit 2",
        }
        assert all(s["picture_age_seconds"] >= 0 for s in streams())

        page = client.get("/dashboard").text
        assert "const REAL_CAMERAS = true" in page
        assert "Open Government Licence" in page
        assert "simulated by" not in page
        assert KEY not in page

        metrics = client.get("/metrics", headers=AUTH).text
        assert (
            'streamwatch_picture_changed_timestamp_seconds{camera="QEW at Exit 1"}'
            in metrics
        )


def test_key_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("ONTARIO_511_KEY", KEY)
    assert create_app(":memory:").state.ontario.key == KEY


def test_real_cameras_are_off_by_default(client):
    assert "const REAL_CAMERAS = false" in client.get("/dashboard").text
