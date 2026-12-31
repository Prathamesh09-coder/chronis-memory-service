"""Optional Playwright exercise using a fresh synthetic account on the loopback server."""

import json
import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def exercise(page):
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(element):
        page.locator("#" + element).click()

    def fill(element, value):
        page.locator("#" + element).fill(value)

    def interrupted(path, selector):
        # Inspect the loading indicator while a synthetic failed response is pending.
        seen = []

        def fail(route):
            seen.append(page.locator(selector).get_attribute("aria-busy"))
            route.fulfill(status=503, json={"detail": "Synthetic service interruption"})

        page.route("**/api/" + path, fail, times=1)
        page.locator(selector).click()
        error = "#modalError" if page.locator("#modal").is_visible() else "#toast"
        expect(page.locator(error)).to_have_text("Synthetic service interruption")
        expect(page.locator(selector)).to_be_enabled()
        assert seen == ["true"], path
        page.locator(error).evaluate("n=>n.textContent=''")

    port = int(os.getenv("CHRONIS_PORT", "8000"))
    page.goto(f"http://127.0.0.1:{port}")
    click("signupTab")
    email = uuid4().hex + "@example.test"
    password = uuid4().hex
    fill("email", email)
    fill("password", password)
    interrupted("signup", "#enter")
    click("enter")
    click("logout")
    expect(page.locator("#enter")).to_be_visible()
    fill("email", email)
    fill("password", password)
    interrupted("login", "#enter")
    click("enter")
    click("addDevice")
    page.locator("#modal input").fill("My locket")
    interrupted("devices", "#modal form button")
    page.locator("#modal form button").click()
    page.get_by_text("Done", exact=True).click()
    interrupted("devices/*/switch", "#power")
    click("power")
    expect(page.locator("#power")).to_have_attribute("aria-checked", "true")
    fill("transcript", "I decided to visit Pune last Tuesday.")
    click("queue")
    fill("transcript", "I will meet Sam tomorrow.")
    interrupted("devices/*/events", "#send")
    click("send")
    expect(page.locator(".event")).to_have_count(2)
    click("power")
    expect(page.locator("#power")).to_have_attribute("aria-checked", "false")
    fill("transcript", "I will test the off state.")
    click("send")
    expect(page.locator("#toast")).to_have_text("Capture is off.")
    page.locator('[data-page="recall"]').click()
    fill("question", "What did I decide?")
    interrupted("recall", "#ask button")
    page.locator("#ask button").click()
    expect(page.locator(".citation")).to_have_count(1)
    expect(page.locator(".citation")).to_contain_text("visit Pune")
    page.set_viewport_size({"width": 390, "height": 844})
    for name in ["capture", "recall", "privacy"]:
        page.locator('[data-page="' + name + '"]').click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
    interrupted("exports", "#startExport")
    click("startExport")
    interrupted("exports/*", "#checkJob")
    click("checkJob")
    interrupted("exports/*/download", "#download")
    with page.expect_download() as dl:
        click("download")
    assert len(json.loads(dl.value.path().read_text())["events"]) == 2
    click("erase")
    interrupted("account", "#modalBody button")
    page.get_by_text("Erase permanently", exact=True).click()
    expect(page.locator("#enter")).to_be_visible()
    assert not errors, errors
    print("Browser flow passed, including loading states and error recovery.")


if __name__ == "__main__":
    with sync_playwright() as pw:
        with pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM_PATH"), headless=True
        ) as browser:
            exercise(browser.new_page(viewport={"width": 1365, "height": 840}))
