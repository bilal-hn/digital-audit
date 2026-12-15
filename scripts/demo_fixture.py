"""Deterministic site responses for Digital Audit verification and demos."""

from digital_audit.crawl_transport import Response
from digital_audit.crawler import Crawler
from digital_audit.results import enrich

SITE_NAME = "Demo Studio"
SITE_URL = "https://studio.example/"
DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "local-fixture-demo"


class StudioTransport:
    def __init__(self, repaired):
        self.repaired = repaired

    def get(self, url, *, max_bytes, interval, deadline, headers_only):
        if url == SITE_URL:
            title = "<title>Demo Studio</title>" if self.repaired else ""
            body = (
                f"{title}<meta name='description' content='Studio portfolio'>"
                "<h1>Demo Studio</h1><h3>Work</h3><a href='/portfolio'>Portfolio</a>"
                "<img src='/studio.jpg'>"
            ).encode()
            return Response(200, {"content-type": "text/html"}, body, response_ms=1450)
        if url == f"{SITE_URL}robots.txt":
            return Response(200, body=b"User-agent: *\nAllow: /")
        if url == f"{SITE_URL}sitemap.xml":
            body = (f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    f'<url><loc>{SITE_URL}</loc></url></urlset>').encode()
            return Response(200, {"content-type": "application/xml"}, body)
        if url == f"{SITE_URL}portfolio":
            return Response(404, response_ms=94)
        if url == f"{SITE_URL}studio.jpg":
            return Response(404, response_ms=82)
        raise AssertionError(f"Unexpected demo fixture URL {url}")


def demo_result(job, *, repaired=False):
    if job["url"] != SITE_URL:
        raise ValueError("Demo mode only processes the controlled fixture.")
    result = Crawler(SITE_URL, max_pages=job["page_limit"], transport=StudioTransport(repaired)).run()
    result["scope"] = {"url": SITE_URL, "max_pages": job["page_limit"]}
    return enrich(result, url=SITE_URL)
