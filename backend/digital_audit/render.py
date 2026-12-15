"""Replay a bounded set of fetched resources in a network-isolated Chromium."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile


_MAX_SNAPSHOT_BYTES = 768 * 1024
_MAX_IPC_BYTES = 6 * _MAX_SNAPSHOT_BYTES + 128


def render(url, html, scripts, policy, *, timeout):
    browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    command = ["unshare", "--user", "--map-current-user", "--net", "--pid", "--fork",
               "--kill-child", "--", sys.executable, str(Path(__file__).resolve())]
    with tempfile.TemporaryDirectory(prefix="digital-audit-render-") as directory:
        environment = {"HOME": directory, "PATH": os.environ.get("PATH", os.defpath),
                       "PLAYWRIGHT_BROWSERS_PATH": browser_path}
        try:
            with tempfile.TemporaryFile() as output:
                with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output,
                                      stderr=subprocess.DEVNULL, text=True, start_new_session=True,
                                      env=environment) as process:
                    try:
                        process.communicate(json.dumps([url, html, scripts, policy]), timeout=timeout)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.communicate()
                        return None
                if process.returncode == 0:
                    output.seek(0)
                    data = output.read(_MAX_IPC_BYTES + 1)
                    if len(data) <= _MAX_IPC_BYTES:
                        return json.loads(data)
        except (OSError, ValueError):
            pass
    return None


def _snapshot(url, html, scripts, policy):
    from playwright.sync_api import sync_playwright

    incomplete = False
    document_used = False

    def mark_incomplete():
        nonlocal incomplete
        incomplete = True

    def intercept(route):
        nonlocal document_used
        request = route.request
        if request.method == "GET" and request.resource_type == "document" and request.url == url and not document_used:
            document_used = True
            route.fulfill(body=html, content_type="text/html; charset=utf-8", headers=policy)
        elif request.method == "GET" and request.resource_type == "script" and request.url in scripts:
            body, media = scripts[request.url]
            route.fulfill(body=body, content_type=media)
        else:
            mark_incomplete()
            route.abort()

    def close_socket(socket):
        mark_incomplete()
        socket.close()

    with sync_playwright() as playwright, playwright.chromium.launch(
        chromium_sandbox=True, timeout=4000,
        args=["--renderer-process-limit=2", "--js-flags=--max-old-space-size=96"],
    ) as browser:
        with browser.new_context(service_workers="block", accept_downloads=False) as context:
            context.route("**/*", intercept)
            context.route_web_socket("**/*", close_socket)
            page = context.new_page()
            page.on("pageerror", lambda _: mark_incomplete())

            page.goto(url, wait_until="domcontentloaded", timeout=3000)
            html = page.evaluate("""async limit => {
                await new Promise(resolve => setTimeout(resolve, 200));
                const root = document.documentElement;
                if (!root) return null;
                const walker = document.createTreeWalker(root, NodeFilter.SHOW_ALL);
                let remaining = limit;
                let count = 0;
                do {
                    const node = walker.currentNode;
                    remaining -= 2 * node.nodeName.length + (node.nodeValue?.length ?? 0);
                    if (node.attributes) {
                        for (const attr of node.attributes) {
                            remaining -= attr.name.length + attr.value.length;
                        }
                    }
                    if (remaining < 0 || ++count > 5000) return null;
                } while (walker.nextNode());
                return root.outerHTML;
            }""", _MAX_SNAPSHOT_BYTES)
            if page.url != url or (html and len(html.encode()) > _MAX_SNAPSHOT_BYTES):
                return {"html": None, "incomplete": True}
            return {"html": html, "incomplete": incomplete}


if __name__ == "__main__":
    print(json.dumps(_snapshot(*json.load(sys.stdin))))
