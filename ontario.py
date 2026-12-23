"""Health checks of real traffic cameras from Ontario 511 (https://511on.ca).

The feed asks for the picture of each camera every few minutes and records
whether it answered, how long it took and whether the picture changed. The
pictures are only compared, never stored.

A web picture says nothing about network packets, so the "loss" of these
cameras is the share of failed checks in the last half hour.

Data: Ontario 511, Open Government Licence - Ontario.
"""

import hashlib
import json
import logging
import time
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event

CAMERAS_URL = "https://511on.ca/api/v2/get/cameras"
PICTURE_HOSTS = {"511on.ca", "www.511on.ca"}
USER_AGENT = "StreamWatch (github.com/FarzanKargozari/streamwatch-testing-ci)"

CAMERA_COUNT = 24
# Every camera is checked once per round. 24 cameras in 5 minutes is about 5
# requests per minute; Ontario 511 allows 10.
ROUND_SECONDS = 300
CHECKS_IN_WINDOW = 6  # half an hour
TIMEOUT_SECONDS = 10
MAX_PICTURE_BYTES = 5_000_000
RETRY_SECONDS = 60

logger = logging.getLogger("streamwatch.ontario")


@dataclass
class Camera:
    """One camera and what the last checks found."""

    name: str
    url: str
    results: deque[bool] = field(default_factory=lambda: deque(maxlen=CHECKS_IN_WINDOW))
    picture: str | None = None
    changed_at: float | None = None

    def failed_percent(self) -> float:
        """Return the share of failed checks in the window, in percent."""
        return round(100 * self.results.count(False) / len(self.results), 1)


def fetch(url: str) -> tuple[str, bytes]:
    """Return the content type and body of ``url``. Raises OSError on failure."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.headers.get_content_type(), response.read(MAX_PICTURE_BYTES)


def choose_cameras(listing: list[dict], count: int = CAMERA_COUNT) -> list[Camera]:
    """Pick ``count`` working cameras from the Ontario 511 camera list.

    The order comes from a hash of the camera id. So the choice is spread over
    the province, and stays the same when other cameras are added or removed.
    """
    found = []
    for item in listing:
        for view in item.get("Views") or []:
            url = urllib.parse.urlsplit(view.get("Url") or "")
            if (
                view.get("Status") == "Enabled"
                and url.scheme == "https"
                and url.hostname in PICTURE_HOSTS
            ):
                found.append((str(item["Id"]), item, url.geturl()))
                break  # one view per camera is enough
    found.sort(key=lambda entry: hashlib.sha256(entry[0].encode()).hexdigest())

    cameras: dict[str, Camera] = {}
    for camera_id, item, url in found[:count]:
        place = item.get("Location") or item.get("Roadway") or "Camera"
        # A slash would split the camera name in the API path
        name = " ".join(str(place).replace("/", "-").split())[:60]
        if name in cameras:
            name = f"{name} ({camera_id})"
        cameras[name] = Camera(name, url)
    return list(cameras.values())


class OntarioFeed:
    """Checks real cameras one by one and stores the result as readings."""

    def __init__(
        self,
        key: str,
        store: Callable[[str, float, float], None],
        on_picture_change: Callable[[str], None] = lambda _: None,
        fetch: Callable[[str], tuple[str, bytes]] = fetch,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.key = key
        self.store = store
        self.on_picture_change = on_picture_change
        self.fetch = fetch
        self.clock = clock
        self.cameras: dict[str, Camera] = {}

    def load(self) -> None:
        """Get the camera list. Raises OSError or ValueError on failure."""
        query = urllib.parse.urlencode({"key": self.key, "format": "json"})
        _, body = self.fetch(f"{CAMERAS_URL}?{query}")
        cameras = choose_cameras(json.loads(body))
        if not cameras:
            raise ValueError("no usable camera in the Ontario 511 list")
        self.cameras = {camera.name: camera for camera in cameras}

    def check(self, camera: Camera) -> None:
        """Ask for one picture and store the result."""
        start = self.clock()
        try:
            content_type, picture = self.fetch(camera.url)
            ok = content_type.startswith("image/") and len(picture) > 0
        except OSError:
            ok = False
        milliseconds = round((self.clock() - start) * 1000, 1)

        camera.results.append(ok)
        if ok:
            digest = hashlib.sha256(picture).hexdigest()
            if digest != camera.picture:
                camera.picture = digest
                camera.changed_at = self.clock()
                self.on_picture_change(camera.name)
        self.store(camera.name, camera.failed_percent(), milliseconds)

    def picture_age(self, name: str) -> float | None:
        """Return the seconds since the picture last changed, if known."""
        camera = self.cameras.get(name)
        if camera is None or camera.changed_at is None:
            return None
        return self.clock() - camera.changed_at

    def run(self, stop: Event) -> None:
        """Check cameras until ``stop`` is set. Errors are logged, never raised."""
        while not self.cameras and not stop.is_set():
            try:
                self.load()
                logger.info("Checking %d Ontario 511 cameras", len(self.cameras))
            except (OSError, ValueError) as error:
                # Only the kind of error: the address contains the key
                logger.error("Camera list not loaded: %s", type(error).__name__)
                stop.wait(RETRY_SECONDS)

        while not stop.is_set():
            for camera in self.cameras.values():
                try:
                    self.check(camera)
                except Exception:
                    logger.exception("Check of %s was not stored", camera.name)
                if stop.wait(ROUND_SECONDS / len(self.cameras)):
                    return
