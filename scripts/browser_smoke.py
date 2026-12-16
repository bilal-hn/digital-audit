"""Test and optionally record the dashboard against a controlled audit fixture."""

import argparse
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from demo_fixture import DEMO_EMAIL, DEMO_PASSWORD, SITE_NAME, SITE_URL, demo_result
from digital_audit.api import create_app
from digital_audit.config import Settings
from digital_audit.database import Database
from digital_audit.repository import HISTORY_PAGE_SIZE, Repository
from digital_audit.worker import process_one


def finish_fixture_audit(page, repository, repaired):
    release = threading.Event()

    def run(job):
        if not release.wait(timeout=15):
            raise TimeoutError("The browser did not observe the running audit.")
        return demo_result(job, repaired=repaired)

    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(process_one, repository, run)
        try:
            expect(page.get_by_role("heading", name="Scanning your website", exact=True)).to_be_visible(timeout=8_000)
        finally:
            release.set()
        assert future.result(timeout=15)


def verify_history_pagination(page, repository, site):
    for _ in range(HISTORY_PAGE_SIZE - 1):
        repository.enqueue(site["workspace_id"], site["id"], 1)
        assert repository.finish(repository.claim(), "failed", error="Fixture history entry.")
    page.reload()
    page.get_by_role("button", name=re.compile(rf"^{re.escape(SITE_NAME)}(?:\s|$)")).click()
    history = page.locator("section").filter(has=page.get_by_role("heading", name="Audit history", exact=True))
    expect(history.get_by_text(f"{HISTORY_PAGE_SIZE} runs", exact=True)).to_be_visible()
    page.get_by_role("button", name="Load older audits", exact=True).press("Enter")
    expect(history.get_by_text(f"{HISTORY_PAGE_SIZE + 1} runs", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Load older audits", exact=True)).to_have_count(0)
    history.get_by_role("button", name=re.compile(r"^Open audit from ")).last.press("Enter")
    expect(page.get_by_role("heading", name="Health score", exact=True)).to_be_visible()
    page.locator(".back-link").click()
    expect(history.get_by_text(f"{HISTORY_PAGE_SIZE + 1} runs", exact=True)).to_be_visible()


def visit(page, address, repository, output):
    page.goto(address)
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    page.get_by_label("Email").fill(DEMO_EMAIL)
    page.get_by_label("Password").fill("wrong-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_text("The email or password is incorrect.")).to_be_visible()
    page.get_by_label("Password").fill(DEMO_PASSWORD)
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    assert page.locator(".route-stage").evaluate("(element) => getComputedStyle(element).animationName") == "route-arrive"
    page.emulate_media(reduced_motion="reduce")
    reduced_animation = page.locator(".route-stage").evaluate("(element) => getComputedStyle(element).animationName")
    assert reduced_animation == "none", reduced_animation
    page.emulate_media(reduced_motion="no-preference")
    tour = page.get_by_role("dialog")
    expect(tour.get_by_role("heading", name="Your audit workspace", exact=True)).to_be_visible()
    tour.get_by_label("Don’t show again").check()
    tour.get_by_role("button", name="Skip", exact=True).click()
    expect(tour).to_have_count(0)
    page.reload()
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.wait_for_function("""() => {
      const home = document.querySelector('.dashboard-home');
      return home && home.getAnimations({ subtree: true }).every((animation) => animation.playState === 'finished');
    }""")
    page.screenshot(path=output / f"dashboard-{page.viewport_size['width']}.png")
    page.get_by_role("button", name="Add website", exact=True).first.click()
    dialog = page.get_by_role("dialog")
    page.get_by_label("Website name").fill(SITE_NAME)
    page.get_by_label("Website URL").fill(SITE_URL)
    with page.expect_response(lambda response: response.url.endswith("/api/websites") and response.status == 201) as created:
        dialog.get_by_role("button", name="Add website", exact=True).click()
    site = created.value.json()
    expect(page.get_by_role("heading", name=SITE_NAME, exact=True)).to_be_visible()

    edit = page.get_by_role("button", name="Edit", exact=True)
    edit.press("Enter")
    name = dialog.get_by_label("Website name")
    expect(name).to_be_focused()
    name.press("Escape")
    expect(dialog).to_have_count(0)
    expect(edit).to_be_focused()
    edit.press("Enter")
    updated_name = f"{SITE_NAME} updated"
    name.fill(updated_name)
    name.press("Enter")
    expect(page.get_by_role("heading", name=updated_name, exact=True)).to_be_visible()
    edit.click()
    name.fill(SITE_NAME)
    dialog.get_by_role("button", name="Save changes", exact=True).click()
    expect(page.get_by_role("heading", name=SITE_NAME, exact=True)).to_be_visible()

    for repaired in (False, True):
        page.get_by_role("button", name="Run audit", exact=True).first.click()
        expect(page.get_by_role("heading", name="Audit results", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Your audit is in the queue", exact=True)).to_be_visible()
        finish_fixture_audit(page, repository, repaired)
        expect(page.get_by_role("heading", name="Health score", exact=True)).to_be_visible()
        if not repaired:
            finding = page.locator("details").filter(has_text=re.compile(r"no non-empty title", re.I)).first
            finding.locator("summary").press("Enter")
            expect(finding.get_by_text("Source page", exact=True)).to_be_visible()
            page.get_by_role("button", name="Pages", exact=True).click()
            checked_page = page.get_by_role("row").filter(has=page.get_by_role("cell", name="Checked", exact=True))
            expect(checked_page.get_by_role("cell", name="200", exact=True)).to_be_visible()
            rendering = page.locator(".provider").filter(has=page.get_by_role("heading", name="Browser rendering", exact=True))
            expect(rendering.get_by_text("Unavailable", exact=True)).to_be_visible()
            expect(rendering.get_by_text("Suspected dynamic pages", exact=True)).to_be_visible()
            expect(rendering.get_by_text("Rendered pages", exact=True)).to_be_visible()
            if page.viewport_size["width"] < 500:
                overflow = page.evaluate("""() => [...document.querySelectorAll('body *')]
                  .map((element) => ({ element, rect: element.getBoundingClientRect() }))
                  .filter(({ element, rect }) => rect.right > innerWidth + 1 && getComputedStyle(element).position !== 'fixed')
                  .map(({ element, rect }) => ({ tag: element.tagName, className: element.className?.toString(), right: Math.round(rect.right), width: Math.round(rect.width) }))
                  .slice(0, 12)""")
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), overflow
            page.get_by_role("button", name="Recommendations", exact=True).click()
            expect(page.get_by_text("Rule-based guidance", exact=False).first).to_be_visible()
            page.get_by_role("button", name=re.compile(rf"^{re.escape(SITE_NAME)}(?:\s|$)")).click()

    workspace_nav = page.get_by_role("navigation", name="Workspace")
    compare_nav = workspace_nav.get_by_role("button", name="Compare", exact=True)
    compare_nav.click()
    expect(compare_nav).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("heading", name="Compare audits", exact=True)).to_be_visible()
    choose_audit = page.get_by_role("button", name="Choose baseline", exact=True)
    expect(choose_audit).to_have_count(2)
    choose_audit.first.click()
    expect(page.get_by_label("Baseline audit")).to_be_visible()
    page.get_by_label("Baseline audit").select_option(index=1)
    page.route(
        re.compile(r"/api/audits/[^/]+/compare\?"),
        lambda route: route.fulfill(status=503, json={"detail": "Comparison temporarily unavailable."}),
        times=1,
    )
    page.locator(".comparison-form").get_by_role("button", name="Compare", exact=True).press("Enter")
    comparison_error = page.get_by_role("alert").filter(has_text="Comparison temporarily unavailable.")
    expect(comparison_error).to_be_visible()
    comparison_error.get_by_role("button", name="Retry", exact=True).press("Enter")
    expect(page.get_by_role("heading", name="Resolved", exact=False)).to_be_visible()
    expect(page.get_by_text(re.compile(r"no non-empty title", re.I)).first).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role("button", name="Download PDF", exact=True).click()
    pdf_path = output / f"report-{page.viewport_size['width']}.pdf"
    download.value.save_as(pdf_path)
    assert pdf_path.read_bytes().startswith(b"%PDF")
    if page.viewport_size["width"] < 500:
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(path=output / f"audit-{page.viewport_size['width']}.png")
    page.get_by_role("button", name=re.compile(rf"^{re.escape(SITE_NAME)}(?:\s|$)")).click()
    page.get_by_role("main").get_by_role("button", name="Archive", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Archive website", exact=True).click()
    expect(page.get_by_role("button", name="Restore", exact=True)).to_be_visible()
    page.get_by_role("button", name="Archived websites", exact=True).click()
    page.get_by_role("button", name=re.compile(rf"^{re.escape(SITE_NAME)}(?:\s|$)")).click()
    expect(page.get_by_role("heading", name="Audit history", exact=True)).to_be_visible()
    expect(page.get_by_text("2 runs", exact=True)).to_be_visible()
    page.get_by_role("button", name="Restore", exact=True).press("Enter")
    expect(page.get_by_role("button", name="Run audit", exact=True)).to_be_enabled()
    verify_history_pagination(page, repository, site)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/browser"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("PAGESPEED_API_KEY", None)
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        for viewport in ({"width": 1440, "height": 1000}, {"width": 390, "height": 844}):
            with tempfile.TemporaryDirectory() as directory:
                settings = Settings(f"sqlite:///{directory}/smoke.sqlite3", DEMO_EMAIL, DEMO_PASSWORD)
                app = create_app(settings)
                repository = Repository(Database(settings.database_url))
                config = uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning")
                server = uvicorn.Server(config)
                thread = threading.Thread(target=server.run)
                thread.start()
                context = None
                try:
                    start_deadline = time.monotonic() + 10
                    while not server.started and thread.is_alive() and time.monotonic() < start_deadline:
                        time.sleep(0.05)
                    if not server.started:
                        raise RuntimeError("The dashboard server failed to start.")
                    context = browser.new_context(
                        viewport=viewport,
                        record_video_dir=args.output if args.record else None,
                        record_video_size=viewport if args.record else None,
                    )
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    try:
                        visit(page, f"http://127.0.0.1:{args.port}", repository, args.output)
                        assert not errors, errors
                    except Exception:
                        page.screenshot(path=args.output / f"failure-{viewport['width']}.png")
                        raise
                    print(f"Browser journey passed at {viewport['width']} px.")
                finally:
                    if context is not None:
                        context.close()
                    server.should_exit = True
                    thread.join(timeout=10)


if __name__ == "__main__":
    main()
