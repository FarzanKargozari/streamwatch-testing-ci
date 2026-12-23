"""Save a picture of the running Grafana dashboard (used by CI and the README)."""

import sys

from playwright.sync_api import sync_playwright

URL = "http://localhost:3001/d/streamwatch?kiosk&theme=light&from=now-3m&to=now"

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1400, "height": 1150})
    page.goto(URL)
    page.get_by_text("Active alerts").wait_for()
    page.wait_for_timeout(10_000)  # let every panel load its data
    page.screenshot(path=sys.argv[1])
    browser.close()
