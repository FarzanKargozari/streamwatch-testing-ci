"""End-to-end tests: what a person sees on the live dashboard.

A real browser (Chromium, via Playwright) opens the dashboard while the test
sends telemetry to the real server. The page refreshes every second, so the
checks wait for the page to update instead of sleeping.

Run with: pytest -m e2e
"""

import json
import urllib.parse
import urllib.request
import uuid

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e

UPDATE_TIMEOUT_MS = 5_000


def send(server_url: str, stream_id: str, loss: float, latency: float = 20) -> None:
    request = urllib.request.Request(
        f"{server_url}/api/streams/{urllib.parse.quote(stream_id, safe='')}/telemetry",
        data=json.dumps({"packet_loss_percent": loss, "latency_ms": latency}).encode(),
        headers={"Content-Type": "application/json", "x-api-key": "training-key"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.status == 201


def unique(name: str) -> str:
    return f"{name}-{uuid.uuid4().hex[:6]}"


def card(page: Page, stream_id: str):
    return page.locator("article.card", has_text=stream_id)


def test_dashboard_loads_and_shows_live_status(page: Page, server_url: str):
    page.goto(f"{server_url}/")

    expect(page).to_have_url(f"{server_url}/dashboard")
    expect(page).to_have_title("StreamWatch · Live dashboard")
    expect(page.locator("#live-text")).to_contain_text(
        "Live", timeout=UPDATE_TIMEOUT_MS
    )


def test_healthy_camera_shows_ok(page: Page, server_url: str):
    camera = unique("cam-ok")
    send(server_url, camera, loss=0.4, latency=18)

    page.goto(f"{server_url}/dashboard")

    camera_card = card(page, camera)
    expect(camera_card).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    expect(camera_card.locator(".badge")).to_have_text("OK")
    expect(camera_card).not_to_have_class("card alarm")
    expect(camera_card).to_contain_text("0.4%")
    expect(camera_card).to_contain_text("18 ms")


def test_camera_turns_red_on_alarm_and_recovers(page: Page, server_url: str):
    camera = unique("cam-alarm")
    send(server_url, camera, loss=0.5)
    page.goto(f"{server_url}/dashboard")
    camera_card = card(page, camera)
    expect(camera_card.locator(".badge")).to_have_text("OK", timeout=UPDATE_TIMEOUT_MS)

    # Packet loss reaches the threshold: the card turns red and is logged
    send(server_url, camera, loss=2)
    expect(camera_card).to_have_class("card alarm", timeout=UPDATE_TIMEOUT_MS)
    expect(camera_card.locator(".badge")).to_have_text("ALARM")
    expect(page.locator("#log")).to_contain_text(f"{camera} ALARM: 2.0% loss")

    # Packet loss recovers: the card goes back to normal
    send(server_url, camera, loss=0.1)
    expect(camera_card.locator(".badge")).to_have_text("OK", timeout=UPDATE_TIMEOUT_MS)
    expect(page.locator("#log")).to_contain_text(f"{camera} recovered")


def test_camera_name_cannot_inject_html(page: Page, server_url: str):
    """A stream id is shown as text, never run as HTML (no stored XSS)."""
    payload = f'<img src=x onerror="window.__xss = 1">{uuid.uuid4().hex[:6]}'
    send(server_url, payload, loss=5)

    page.goto(f"{server_url}/dashboard")

    expect(card(page, payload)).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    assert page.evaluate("window.__xss") is None
    assert page.locator("article.card img").count() == 0
