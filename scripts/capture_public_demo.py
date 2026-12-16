"""Record a feature walkthrough using recent, real public-site audit results.

Run scripts/live_validation.py first. Its JSON snapshots seed an isolated demo
workspace; the final website is added and audited from the browser itself.
"""

import argparse
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

from digital_audit.api import create_app
from digital_audit.config import Settings
from digital_audit.database import Database
from digital_audit.identity import bootstrap
from digital_audit.repository import Repository
from digital_audit.worker import process_one


WORKSPACE = "sm-digital"
EMAIL = "demo@example.com"
PASSWORD = "public-sites-demo-only"
MAX_PAGES = 5
TARGETS = {
    "books.toscrape.com": ("Books to Scrape", "https://books.toscrape.com/"),
    "quotes.toscrape.com": ("Quotes to Scrape", "https://quotes.toscrape.com/"),
    "www.scrapethissite.com": ("Scrape This Site", "https://www.scrapethissite.com/pages/"),
    "testingurl.dev": ("TestingURL.dev", "https://testingurl.dev/"),
    "scrapingsandbox.com": ("Scraping Sandbox", "https://scrapingsandbox.com/"),
}


def load_audit(path: Path) -> dict:
    audit = json.loads(path.read_text(encoding="utf-8"))
    host = (urlsplit(audit["url"]).hostname or "").lower()
    if host not in TARGETS or not audit.get("result", {}).get("coverage", {}).get("checked"):
        raise ValueError(f"{path} is not a measured result from one of the five demo targets.")
    return audit


def add_result(repository: Repository, website_id: str, audit: dict) -> None:
    queued = repository.enqueue(WORKSPACE, website_id, MAX_PAGES)
    if not queued:
        raise RuntimeError("Could not queue the saved public audit result.")
    job = repository.claim()
    if not job or job["id"] != queued["id"]:
        raise RuntimeError("Could not claim the saved public audit result.")
    if not repository.finish(job, audit["status"], result=audit["result"], error=audit.get("error")):
        raise RuntimeError("Could not save the measured public audit result.")


def import_audits(repository: Repository, paths: list[Path]) -> dict[str, str]:
    site_ids: dict[str, str] = {}
    for path in paths:
        audit = load_audit(path)
        host = (urlsplit(audit["url"]).hostname or "").lower()
        name, url = TARGETS[host]
        if host == "scrapingsandbox.com":
            continue
        if host not in site_ids:
            site = repository.add_website(WORKSPACE, name, url)
            site_ids[host] = site["id"]
        add_result(repository, site_ids[host], audit)
    if len(site_ids) != 4 or len(repository.history(WORKSPACE, site_ids["books.toscrape.com"])) < 2:
        raise ValueError("Pass measured results for four sites and two Books to Scrape runs.")
    return site_ids


def measured_paths(directories: list[Path]) -> list[Path]:
    measured = []
    for directory in directories:
        for path in directory.glob("*.json"):
            try:
                audit = load_audit(path)
            except (ValueError, KeyError, OSError, json.JSONDecodeError):
                continue
            measured.append((audit.get("created_at", ""), path))
    return [path for _, path in sorted(measured)]


def run_demo(page, repository, public_audit, report_path: Path, expected_email: str, start_worker) -> None:
    page_errors = []
    page.on("pageerror", page_errors.append)

    def chapter(title: str, detail: str) -> None:
        page.evaluate("""({title, detail}) => {
          document.getElementById('demo-caption')?.remove();
          const box = document.createElement('div');
          box.id = 'demo-caption';
          box.setAttribute('aria-hidden', 'true');
          box.style.cssText = 'position:fixed;z-index:99999;top:18px;right:18px;max-width:370px;padding:12px 16px;border:1px solid #c9d8ff;border-radius:12px;background:rgba(255,255,255,.97);box-shadow:0 12px 40px #172b5540;color:#17233b;font:600 14px/1.4 system-ui,sans-serif;pointer-events:none';
          box.innerHTML = `<div style="color:#2552cc;font-size:11px;letter-spacing:.12em;text-transform:uppercase">Digital Audit · walkthrough</div><strong style="display:block;margin-top:4px;font-size:16px">${title}</strong><span style="display:block;margin-top:3px;color:#52627d;font-size:12px;font-weight:450">${detail}</span>`;
          document.body.append(box);
        }""", {"title": title, "detail": detail})
        page.wait_for_timeout(1100)

    def click(locator) -> None:
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box:
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=8)
            page.wait_for_timeout(180)
        locator.click()
        page.wait_for_timeout(650)

    page.goto("http://127.0.0.1:8765", wait_until="networkidle")
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    page.get_by_label("Email").fill(expected_email)
    page.get_by_label("Password").fill(PASSWORD)
    click(page.get_by_role("button", name="Sign in", exact=True))
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()

    chapter("A guided start", "A first-run tour explains how the audit workspace fits together.")
    tour = page.get_by_role("dialog")
    for _ in range(3):
        click(tour.get_by_role("button", name="Next", exact=False))
    tour.get_by_label("Don’t show again").check()
    click(tour.get_by_role("button", name="Get started", exact=True))
    expect(tour).to_have_count(0)
    chapter("Workspace dashboard", "Five real practice domains, measured scores, issues and recent audit activity.")
    page.wait_for_function("""() => {
      const root = document.querySelector('.dashboard-home');
      return root && root.getAnimations({subtree:true}).every(a => a.playState === 'finished');
    }""")
    dashboard_sites = page.locator(".dashboard-metric").filter(has_text="Active websites")
    expect(dashboard_sites.locator("dd strong .sr-only")).to_have_text("4")

    nav = page.get_by_role("navigation", name="Workspace")
    chapter("Website directory", "Search, inspect, add, edit, archive and restore saved audit targets.")
    click(nav.get_by_role("button", name="Websites", exact=True))
    expect(page.get_by_role("heading", name="Websites", exact=True)).to_be_visible()
    search = page.get_by_label("Search websites")
    search.fill("Books")
    expect(page.get_by_role("button", name="Books to Scrape", exact=True)).to_be_visible()
    page.wait_for_timeout(500)
    search.fill("")

    click(page.get_by_role("button", name="Add website", exact=True))
    editor = page.get_by_role("dialog")
    editor.get_by_label("Website name").fill("Scraping Sandbox")
    editor.get_by_label("Website URL").fill(TARGETS["scrapingsandbox.com"][1])
    with page.expect_response(lambda response: response.url.endswith("/api/websites") and response.request.method == "POST" and response.status == 201) as created:
        click(editor.get_by_role("button", name="Add website", exact=True))
    site = created.value.json()
    add_result(repository, site["id"], public_audit)
    start_worker()
    page.reload(wait_until="networkidle")
    click(nav.get_by_role("button", name="Websites", exact=True))
    click(page.get_by_role("button", name="Scraping Sandbox", exact=True))
    expect(page.get_by_role("heading", name="Scraping Sandbox", exact=True)).to_be_visible()

    chapter("Start a live audit", "This scan runs against the newly added public sandbox and obeys its crawl rules.")
    click(nav.get_by_role("button", name="New audit", exact=True))
    expect(page.get_by_role("heading", name="Start an audit", exact=True)).to_be_visible()
    target = page.locator(".launch-site").filter(has_text="Scraping Sandbox")
    with page.expect_response(lambda response: "/api/websites/" in response.url and response.url.endswith("/audits") and response.request.method == "POST" and response.status == 202):
        click(target.get_by_role("button", name="Run audit", exact=True))
    expect(page.locator(".scan-panel")).to_be_visible(timeout=10_000)
    page.wait_for_timeout(2400)
    expect(page.get_by_role("heading", name="Health score", exact=True)).to_be_visible(timeout=180_000)

    chapter("Evidence-backed results", "Review severity, source pages, crawl coverage, category scores and practical recommendations.")
    findings = page.locator("details.finding")
    if findings.count():
        click(findings.first.locator("summary"))
        expect(findings.first.get_by_text("Source page", exact=True)).to_be_visible()
    click(page.get_by_role("button", name="Pages", exact=True))
    expect(page.get_by_role("heading", name="Crawled pages", exact=True)).to_be_visible()
    click(page.get_by_role("button", name="Recommendations", exact=True))
    expect(page.get_by_role("heading", name="Recommendations", exact=True)).to_be_visible()

    chapter("Compare audit history", "Choose the two measured Books to Scrape runs and review their differences.")
    click(nav.get_by_role("button", name="Compare", exact=True))
    expect(page.get_by_role("heading", name="Compare audits", exact=True)).to_be_visible()
    book_row = page.locator(".launch-site").filter(has_text="Books to Scrape").first
    click(book_row.get_by_role("button", name="Choose baseline", exact=True))
    baseline = page.get_by_label("Baseline audit")
    expect(baseline).to_be_visible()
    baseline.select_option(index=1)
    click(page.locator(".comparison-form").get_by_role("button", name="Compare", exact=True))
    expect(page.locator(".comparison-results")).to_be_visible(timeout=30_000)

    chapter("Reports you can share", "Open a saved run and download its current, evidence-based PDF report.")
    click(nav.get_by_role("button", name="Reports", exact=True))
    expect(page.get_by_role("heading", name="Reports", exact=True)).to_be_visible()
    # Use the original five-page sample for the report, not a short comparison rerun.
    report_row = page.locator(".launch-site").filter(has_text="Books to Scrape").last
    click(report_row.get_by_role("button", name="Open report", exact=True))
    expect(page.get_by_role("heading", name="Health score", exact=True)).to_be_visible()
    with page.expect_download() as download:
        click(page.get_by_role("button", name="Download PDF", exact=True))
    download.value.save_as(report_path)
    if not report_path.read_bytes().startswith(b"%PDF"):
        raise RuntimeError("The downloaded demo report is not a PDF.")

    chapter("Edit, archive and restore", "Website history stays available when a site is archived and restored.")
    click(nav.get_by_role("button", name="Websites", exact=True))
    click(page.get_by_role("button", name="TestingURL.dev", exact=True))
    click(page.get_by_role("button", name="Edit", exact=True))
    editor = page.get_by_role("dialog")
    name = editor.get_by_label("Website name")
    name.fill("TestingURL.dev · demo")
    click(editor.get_by_role("button", name="Save changes", exact=True))
    expect(page.get_by_role("heading", name="TestingURL.dev · demo", exact=True)).to_be_visible()
    click(page.get_by_role("button", name="Edit", exact=True))
    name = page.get_by_role("dialog").get_by_label("Website name")
    name.fill("TestingURL.dev")
    click(page.get_by_role("dialog").get_by_role("button", name="Save changes", exact=True))
    click(page.get_by_role("main").get_by_role("button", name="Archive", exact=True))
    confirm = page.get_by_role("dialog")
    click(confirm.get_by_role("button", name="Archive website", exact=True))
    click(nav.get_by_role("button", name="Archive", exact=True))
    expect(page.get_by_role("heading", name="Archived websites", exact=True)).to_be_visible()
    click(page.get_by_role("button", name="TestingURL.dev", exact=True))
    click(page.get_by_role("button", name="Restore", exact=True))

    chapter("Return to the overview", "Five practice domains remain in the restored workspace. The walkthrough choice persists locally.")
    click(nav.get_by_role("button", name="Dashboard", exact=True))
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    page.reload(wait_until="networkidle")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("heading", name="Dashboard", exact=True)).to_be_visible()
    page.wait_for_timeout(1400)
    page.evaluate("document.getElementById('demo-caption')?.remove()")
    click(page.get_by_role("button", name="Sign out", exact=True))
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    if page_errors:
        raise AssertionError("The demo browser reported page errors: " + "; ".join(map(str, page_errors)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--audit-json", action="append", type=Path,
                          help="Measured JSON emitted by scripts/live_validation.py; repeat for each run.")
    sources.add_argument("--results-dir", action="append", type=Path,
                         help="Directory of JSON results emitted by scripts/live_validation.py; repeat to combine runs.")
    parser.add_argument("--video", type=Path, default=Path("docs/digital-audit-demo.mp4"))
    parser.add_argument("--report", type=Path, default=Path("docs/sample-report.pdf"))
    args = parser.parse_args()
    audit_paths = args.audit_json if args.audit_json else measured_paths(args.results_dir)
    if not audit_paths:
        raise ValueError("No measured audit JSON files were found.")
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("PAGESPEED_API_KEY", None)
    os.environ["AUDIT_WEB_DIST"] = str(Path(__file__).resolve().parents[1] / "frontend" / "dist")
    for path in (args.video, args.report):
        path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="digital-audit-public-demo-") as directory:
        temp = Path(directory)
        database = Database(f"sqlite:///{temp / 'demo.sqlite3'}")
        database.migrate()
        bootstrap(database, EMAIL, PASSWORD)
        repository = Repository(database)
        sites = import_audits(repository, audit_paths)

        public_audit = next(load_audit(path) for path in audit_paths
                            if (urlsplit(json.loads(path.read_text(encoding="utf-8"))["url"]).hostname or "").lower() == "scrapingsandbox.com")
        app = create_app(Settings(database_url=f"sqlite:///{temp / 'demo.sqlite3'}", admin_email=EMAIL,
                                  admin_password=PASSWORD, max_pages=MAX_PAGES))
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="error"))
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()
        deadline = time.monotonic() + 20
        while not server.started and server_thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("The isolated demo API failed to start.")

        worker_stop = threading.Event()
        worker_active = threading.Event()

        def work_queue() -> None:
            worker_repository = Repository(Database(f"sqlite:///{temp / 'demo.sqlite3'}"))
            while not worker_stop.is_set():
                if not worker_active.wait(0.25):
                    continue
                try:
                    if process_one(worker_repository):
                        continue
                except Exception as error:
                    print(f"Demo worker: {error}", flush=True)
                worker_stop.wait(0.25)

        worker_thread = threading.Thread(target=work_queue, daemon=True)
        worker_thread.start()
        video_dir = temp / "video"
        video_dir.mkdir()
        browser = None
        context = None
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                context = browser.new_context(viewport={"width": 1280, "height": 800},
                                             record_video_dir=str(video_dir),
                                             record_video_size={"width": 1280, "height": 800},
                                             accept_downloads=True)
                try:
                    page = context.new_page()
                    run_demo(page, repository, public_audit, args.report.resolve(), EMAIL, worker_active.set)
                except Exception:
                    if "page" in locals():
                        page.screenshot(path=str(temp / "demo-failure.png"), full_page=True)
                    raise
                finally:
                    context.close()
                    context = None
                    browser.close()
                    browser = None
            recordings = list(video_dir.glob("*.webm"))
            if len(recordings) != 1:
                raise RuntimeError(f"Expected one browser recording, found {len(recordings)}.")
            subprocess.run(["ffmpeg", "-y", "-i", str(recordings[0]), "-an", "-c:v", "libx264",
                            "-preset", "medium", "-crf", "25", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", str(args.video.resolve())], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            if context is not None:
                context.close()
            if browser is not None:
                browser.close()
            worker_stop.set()
            worker_thread.join(timeout=5)
            server.should_exit = True
            server_thread.join(timeout=10)
        print(f"Recorded {args.video} ({args.video.stat().st_size:,} bytes).")
        print(f"Saved the measured Books to Scrape report to {args.report}.")
        print(f"Seeded four measured practice sites; added {TARGETS['scrapingsandbox.com'][0]} from the UI.")
        print(f"Demo workspace started with {len(sites)} sites and real audit snapshots.")


if __name__ == "__main__":
    main()
