from contextlib import contextmanager
import gzip
import json
import os
import socket
import time
import unittest
from unittest.mock import Mock, patch

from digital_audit.crawler import Crawler, crawl
from digital_audit.crawl_content import image_dimensions, parse_robots
from digital_audit.crawl_transport import FetchError, PublicTransport, Response, _PinnedConnection, _resolve, normalize_url
from digital_audit.render import render


BASE = "https://audit.example"
SITEMAP = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://audit.example/</loc></url></urlset>'


class Routes:
    def __init__(self, routes):
        self.routes = {f"{BASE}/robots.txt": Response(200), f"{BASE}/sitemap.xml": Response(200, body=SITEMAP)}
        self.routes.update(routes)
        self.requests = []

    def get(self, url, *, max_bytes, interval, deadline, headers_only):
        self.requests.append((url, interval, headers_only))
        response = self.routes[url]
        if isinstance(response, Exception):
            raise response
        body = b"" if headers_only else response.body
        return Response(response.status, response.headers, body[:max_bytes], response.response_ms, len(body) > max_bytes)


def page(source, *, response_ms=100):
    return Response(200, {"content-type": "text/html; charset=utf-8"}, source.encode(), response_ms)


class CrawlerTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("DIGITAL_AUDIT_TEST_RENDER") == "1", "Requires isolated Chromium")
    def test_isolated_chromium_replays_only_supplied_responses(self):
        script = "document.addEventListener('DOMContentLoaded', () => { document.body.innerHTML = '<h1>Rendered</h1>'; });"
        url = f"{BASE}/"
        target = f"{BASE}/app.js"
        html = '<script src="/app.js"></script>'
        snapshot = render(url, html, {target: (script, "text/javascript")}, {}, timeout=8)
        self.assertIsNotNone(snapshot)
        self.assertFalse(snapshot["incomplete"])
        self.assertIn("<h1>Rendered</h1>", snapshot["html"])
        blocked = render(url, html, {}, {}, timeout=8)
        self.assertTrue(blocked["incomplete"])
        changed = render(url, "<script>history.replaceState(null, '', '/elsewhere')</script>", {}, {}, timeout=8)
        self.assertEqual(changed, {"html": None, "incomplete": True})

    def test_duplicate_comparison_uses_full_title_and_description(self):
        prefix = "Same prefix " * 30
        routes = Routes({
            f"{BASE}/": page(f'<title>{prefix}A</title><meta name="description" content="{prefix}A"><h1>Home</h1><a href="/next">Next</a>'),
            f"{BASE}/next": page(f'<title>{prefix}B</title><meta name="description" content="{prefix}B"><h1>Next</h1>'),
        })
        result = Crawler(f"{BASE}/", transport=routes).run()
        self.assertFalse(any(item["rule"].startswith("duplicate_") for item in result["findings"]))
        self.assertLessEqual(len(result["pages"][0]["title"]), 250)

    def test_dynamic_shell_replays_only_eligible_scripts_and_audits_rendered_markup(self):
        renderer = Mock(return_value={"html": '<title>Rendered title</title><h1>Rendered</h1><img src="/gone.png">',
                                      "incomplete": False})
        routes = Routes({
            f"{BASE}/robots.txt": Response(200, body=b"User-agent: *\nDisallow: /blocked.js\n"),
            f"{BASE}/": page('<script src="/app.js"></script><script src="/blocked.js"></script>'),
            f"{BASE}/app.js": Response(200, {"content-type": "text/javascript"}, b"// first party"),
            f"{BASE}/gone.png": Response(404),
        })
        result = Crawler(f"{BASE}/", transport=routes, renderer=renderer).run()
        self.assertEqual(renderer.call_args.args[2], {f"{BASE}/app.js": ("// first party", "text/javascript")})
        self.assertFalse(any(url.endswith("/blocked.js") for url, *_ in routes.requests))
        self.assertEqual(result["coverage"]["rendering"]["rendered_pages"], 1)
        self.assertEqual(result["pages"][0]["outcome"], "rendered")
        self.assertIn("broken_image", {item["rule"] for item in result["findings"]})

    def test_technical_seo_and_performance_evidence(self):
        png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\x03\x20\0\0\x02\x58"
        routes = Routes({
            f"{BASE}/": page('''<title>Audit</title><meta name="description" content="Summary">
                <h1>Welcome</h1><h3>Skipped heading</h3><a href="/Other_Page">Other</a>
                <a href="/missing">Missing</a><a href="/gone">Gone</a><a href="/restricted">Restricted</a>
                <a href="/legacy">Legacy</a><img src="/large.png" alt=""><img src="/broken.png">
                <img alt="Decorative"><link rel="stylesheet" href="/style.css">''', response_ms=1500),
            f"{BASE}/Other_Page": page('<title>Audit</title><meta name="description" content="Summary"><h1>Other</h1>'),
            f"{BASE}/missing": Response(404),
            f"{BASE}/gone": Response(410),
            f"{BASE}/restricted": Response(403),
            f"{BASE}/legacy": Response(301, {"location": "/older"}),
            f"{BASE}/older": Response(302, {"location": "/final"}),
            f"{BASE}/final": page('<h1>Final</h1>'),
            f"{BASE}/large.png": Response(200, {"content-type": "image/png"}, png.ljust(400000, b"\0")),
            f"{BASE}/broken.png": Response(404),
            f"{BASE}/style.css": Response(503),
        })
        result = Crawler(f"{BASE}/", transport=routes).run()
        findings = result["findings"]
        rules = {finding["rule"] for finding in findings}
        self.assertEqual({
            "broken_link", "broken_image", "page_load_error", "resource_load_error", "missing_image_source",
            "missing_alt", "missing_title", "missing_meta_description", "duplicate_title", "duplicate_meta_description",
            "heading_structure", "url_structure", "slow_response", "oversized_image", "redirect_chain",
        }, rules)
        self.assertEqual(result["coverage"]["checked"], 3)
        self.assertEqual(result["status"], "partial")
        self.assertEqual({finding["target"] for finding in findings if finding["rule"] == "broken_link"},
                         {f"{BASE}/missing", f"{BASE}/gone"})
        missing_alt = [finding for finding in findings if finding["rule"] == "missing_alt"]
        self.assertEqual([finding["target"] for finding in missing_alt], [f"{BASE}/broken.png"])
        big_image = next(finding for finding in findings if finding["rule"] == "oversized_image")
        self.assertEqual((big_image["evidence"]["width_px"], big_image["evidence"]["height_px"]), (800, 600))
        self.assertTrue(big_image["evidence"]["lower_bound"])
        self.assertIn({"rule": "missing_alt", "url": f"{BASE}/", "target": f"{BASE}/large.png"}, result["checks"])

    def test_robots_and_redirects_never_dial_restricted_destinations(self):
        routes = Routes({
            f"{BASE}/robots.txt": Response(200, body=b"User-agent: *\nDisallow: /private\nCrawl-delay: 4\n"),
            f"{BASE}/": page('<h1>Audit</h1><a href="/private">Private</a><a href="/redirect">Redirect</a>'),
            f"{BASE}/redirect": Response(302, {"location": "http://169.254.169.254/"}),
        })
        result = Crawler(f"{BASE}/", transport=routes).run()
        self.assertEqual({url for url, *_ in routes.requests},
                         {f"{BASE}/robots.txt", f"{BASE}/", f"{BASE}/redirect", f"{BASE}/sitemap.xml"})
        self.assertEqual({interval for _, interval, _ in routes.requests}, {1, 4})
        self.assertIn("robots_disallowed", result["coverage"]["reasons"])
        self.assertIn("unsafe_address", result["coverage"]["reasons"])

    def test_external_checks_do_not_expand_the_crawl(self):
        external = "https://external.example"
        routes = Routes({
            f"{BASE}/": page(f'<h1>Audit</h1><a href="{external}/out">External</a>'),
            f"{external}/robots.txt": Response(404),
            f"{external}/out": page('<h1>External</h1><a href="/unexpected">Unexpected</a>'),
        })
        result = Crawler(f"{BASE}/", transport=routes).run()
        self.assertEqual(result["coverage"]["checked"], 1)
        self.assertIn((f"{external}/out", 1, True), routes.requests)

    def test_query_values_are_redacted_and_checks_keep_separate_identity(self):
        routes = Routes({
            f"{BASE}/": page('<h1>Audit</h1><a href="/docs?id=somevalue">A</a><a href="/docs?id=othervalue">B</a>'),
            f"{BASE}/docs?id=somevalue": Response(404),
            f"{BASE}/docs?id=othervalue": Response(404),
        })
        result = Crawler(f"{BASE}/", transport=routes).run()
        self.assertNotIn("somevalue", json.dumps(result))
        self.assertNotIn("othervalue", json.dumps(result))
        broken = [row for row in result["findings"] if row["rule"] == "broken_link"]
        self.assertEqual({row["target"] for row in broken}, {f"{BASE}/docs?id=REDACTED"})
        self.assertEqual(len({row["target_key"] for row in broken}), 2)

    def test_status_and_budget_reasons_remain_distinct(self):
        routes = Routes({
            f"{BASE}/": page('<h1>Audit</h1><a href="/timeout">Timeout</a><a href="/throttle">Throttle</a>'),
            f"{BASE}/timeout": FetchError("timeout"),
            f"{BASE}/throttle": Response(429),
        })
        result = Crawler(f"{BASE}/", max_pages=1, transport=routes).run()
        self.assertEqual(result["coverage"]["reasons"], {"page_budget": 2, "timeout": 1, "rate_limited": 1})
        self.assertNotIn("broken_link", {row["rule"] for row in result["findings"]})
        self.assertNotIn("duplicate_title", {row["rule"] for row in result["checks"]})

    def test_image_identity_survives_element_reordering(self):
        from digital_audit.results import compare, enrich

        images = ('<img src="/good.png" alt="">', '<img src="/missing.png">')
        snapshots = []
        for order in (images, tuple(reversed(images))):
            result = Crawler(f"{BASE}/", transport=Routes({
                f"{BASE}/": page("<title>Audit</title><h1>Audit</h1>" + "".join(order)),
                f"{BASE}/good.png": Response(200, {"content-type": "image/png"}),
                f"{BASE}/missing.png": Response(404),
            })).run()
            snapshots.append(enrich(result, url=f"{BASE}/"))
        compared = compare(snapshots[1], snapshots[0])
        self.assertFalse(compared["new"])
        self.assertFalse(compared["resolved"])
        self.assertIn("missing_alt", {item["rule"] for item in compared["recurring"]})

    def test_missing_metadata_partner_is_unverified(self):
        from digital_audit.results import compare, enrich

        duplicate = '<title>Audit</title><meta name="description" content="Audit"><h1>Audit</h1>'
        linked = Crawler(f"{BASE}/", transport=Routes({
            f"{BASE}/": page(duplicate + '<a href="/other">Other</a>'),
            f"{BASE}/other": page(duplicate),
        })).run()
        single = Crawler(f"{BASE}/", transport=Routes({f"{BASE}/": page(duplicate)})).run()
        report = compare(enrich(single, url=f"{BASE}/"), enrich(linked, url=f"{BASE}/"))
        self.assertFalse(report["resolved"])
        self.assertEqual(4, sum(item["rule"].startswith("duplicate") for item in report["unverified"]))

    def test_gzip_sitemap_is_parsed(self):
        routes = Routes({
            f"{BASE}/": page("<title>Audit</title><h1>Audit</h1>"),
            f"{BASE}/sitemap.xml": Response(200, {"content-type": "application/gzip"}, gzip.compress(SITEMAP)),
        })
        result = Crawler(f"{BASE}/", transport=routes).run()
        self.assertNotIn("sitemap_invalid", {finding["rule"] for finding in result["findings"]})
        self.assertIn("sitemap_invalid", {check["rule"] for check in result["checks"]})

    def test_robots_and_sitemap_availability_and_validity(self):
        routes = Routes({
            f"{BASE}/robots.txt": Response(200, body=b"User-agent: *\nDisallow broken line\nSitemap: https://audit.example/invalid.xml\nSitemap: https://audit.example/gone.xml"),
            f"{BASE}/": page('<title>Audit</title><meta name="description" content="Audit"><h1>Audit</h1>'),
            f"{BASE}/invalid.xml": Response(200, body=b"<html>not a sitemap</html>"),
            f"{BASE}/gone.xml": Response(404),
        })
        findings = Crawler(f"{BASE}/", transport=routes).run()["findings"]
        self.assertEqual({row["rule"] for row in findings}, {"robots_invalid", "sitemap_invalid", "sitemap_unavailable"})
        routes.routes[f"{BASE}/robots.txt"] = Response(404)
        findings = Crawler(f"{BASE}/", transport=routes).run()["findings"]
        self.assertEqual({row["rule"] for row in findings}, {"robots_unavailable"})

    def test_dynamic_coverage_and_origin_wait_timeout(self):
        result = Crawler(f"{BASE}/", transport=Routes({f"{BASE}/": page('<main id="app"></main><script>init()</script>')})).run()
        self.assertEqual(result["coverage"]["rendering"]["suspected_dynamic_pages"], 1)
        self.assertEqual(result["coverage"]["rendering"]["status"], "unavailable")
        self.assertEqual(result["coverage"]["checked"], 0)
        self.assertNotIn("heading_structure", {finding["rule"] for finding in result["findings"]})
        self.assertNotIn("missing_title", {finding["rule"] for finding in result["findings"]})
        result = Crawler(f"{BASE}/", transport=Routes({f"{BASE}/robots.txt": TimeoutError()})).run()
        self.assertIn("time_budget", result["coverage"]["reasons"])
        self.assertIn("robots_policy_unavailable", result["coverage"]["reasons"])
        self.assertNotIn("robots_disallowed", result["coverage"]["reasons"])
        self.assertEqual(result["status"], "failed")

    def test_robots_longest_match_named_agent_and_allow_ties(self):
        robots = parse_robots('''User-agent: *
            Disallow: /
            User-agent: SM-Digital-Audit
            Disallow: /private/*
            Allow: /private/public$
            Disallow: /same
            Allow: /same
            Crawl-delay: 3
            User-agent: SM-Digital-Audit
            Request-rate: 2/10
        ''')
        self.assertFalse(robots.allows(f"{BASE}/private/others"))
        self.assertFalse(robots.allows(f"{BASE}/private/public?other=1"))
        self.assertTrue(robots.allows(f"{BASE}/private/public"))
        self.assertTrue(robots.allows(f"{BASE}/same"))
        self.assertEqual(robots.interval, 5)

    def test_url_normalization_and_unsafe_seed(self):
        self.assertEqual(normalize_url("HTTPS://AUDIT.Example.:443/a/%2e%2e/test?x=%2f#example"),
                         f"{BASE}/test?x=%2F")
        for url in ("http://localhost/", "http://127.0.0.1/", "http://[::1]/", "http://[::ffff:8.8.8.8]/",
                    "http://[64:ff9b::808:808]/", "https://name:secret@audit.example/", "https://audit.example:22/",
                    "https://audit.example/?access_token=secret"):
            with self.subTest(url=url):
                self.assertEqual(crawl(url)["status"], "failed")

    def test_resolver_rejects_mixed_public_private_results(self):
        public = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 443))
        private = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.1.1.1", 443))
        with patch("digital_audit.crawl_transport.socket.getaddrinfo", return_value=[public, private]):
            with self.assertRaisesRegex(FetchError, "unsafe_address"):
                _resolve("audit.example", 443, 1)

    def test_public_connection_dials_pinned_ip(self):
        with patch("digital_audit.crawl_transport.socket.socket") as socket_factory:
            conn = _PinnedConnection("audit.example", 80, [("8.8.8.8", socket.AF_INET)], secure=False,
                                     deadline=time.monotonic() + 1)
            conn.connect()
            socket_factory.return_value.connect.assert_called_once_with(("8.8.8.8", 80))

    def test_transport_passes_throttle_cooldown_to_shared_guard(self):
        notify = Mock()

        @contextmanager
        def guard(request_origin, interval, deadline):
            self.assertEqual((request_origin, interval), (BASE, 2))
            self.assertGreater(deadline, time.monotonic())
            yield notify

        with patch("digital_audit.crawl_transport._resolve", return_value=[("8.8.8.8", socket.AF_INET)]), \
                patch("digital_audit.crawl_transport._PinnedConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 429
            response.getheaders.return_value = [("Retry-After", "30")]
            connection.return_value.expired = False
            output = PublicTransport(guard).get(f"{BASE}/", max_bytes=100, interval=2, deadline=time.monotonic() + 1)
        self.assertEqual(output.status, 429)
        notify.assert_called_once()
        self.assertAlmostEqual(notify.call_args.args[0] - time.time(), 30, delta=1)

    def test_common_image_prefix_dimensions(self):
        self.assertEqual(image_dimensions(b"GIF89a\x40\x01\xF0\x00"), (320, 240))
        self.assertEqual(image_dimensions(b"\xff\xd8\xff\xc0\x00\x07\x08\x00\xf0\x01\x40"), (320, 240))
        self.assertIsNone(image_dimensions(b"broken bytes"))
