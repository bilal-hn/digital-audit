"""Bounded site audit from public HTTP observations and HTML source."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import gzip
from io import BytesIO
import os
import re
import time
import zlib
from urllib.parse import unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

from .crawl_content import PageContent, Robots, image_dimensions, parse_robots
from .crawl_transport import FetchError, PublicTransport, Response, normalize_url, origin, redact_url

_REDIRECTS = {301, 302, 303, 307, 308}
_BROKEN = {404, 410}
_RESTRICTED = {401, 403, 407, 451}
_INTERACTIVE_PATH = re.compile(r"/(?:logout|log-out|signout|sign-out|unsubscribe|delete|remove)(?:/|[.?#]|$)", re.I)
_NON_PAGE_EXTENSION = re.compile(r"\.(?:avif|bmp|css|csv|docx?|gif|gz|ico|jpe?g|js|json|mov|mp[34]|pdf|png|svg|webm|webp|woff2?|xlsx?|xml|zip)$", re.I)
_SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_MAX_HTML_BYTES = 768 * 1024
_MAX_ROBOTS_BYTES = 512 * 1024
_MAX_SITEMAP_BYTES = 768 * 1024
_MAX_IMAGE_BODY = 384 * 1024
_MAX_RENDER_SCRIPT = 128 * 1024
_SCRIPT_MEDIA = {"text/javascript", "application/javascript", "application/ecmascript", "text/ecmascript"}
DETECTOR_VERSION = "2"
_IMAGE_THRESHOLD = 350 * 1024
_SLOW_RESPONSE_MS = 1200


@dataclass(frozen=True)
class Visit:
    url: str
    response: Response
    redirects: tuple[int, ...] = ()


@dataclass(frozen=True)
class Reference:
    url: str
    kind: str


def _charset(response: Response, fallback: str = "utf-8") -> str:
    media = response.headers.get("content-type", "")
    match = re.search(r"charset\s*=\s*[\"']?([a-zA-Z0-9_-]{1,32})", media, re.I)
    return match[1] if match else fallback


def _html_text(response: Response) -> str:
    try:
        return response.body.decode(_charset(response), errors="replace")
    except (LookupError, UnicodeError):
        return response.body.decode("utf-8", errors="replace")


def _is_html(response: Response) -> bool:
    media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return media in {"text/html", "application/xhtml+xml"} or (not media and response.body.lstrip().startswith(b"<"))


def _status_reason(status: int) -> str | None:
    if status in _RESTRICTED:
        return "access_restricted"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "server_error"
    if status == 408 or status == 425:
        return "transient_http_error"
    if status >= 400 and status not in _BROKEN:
        return "http_error"
    return None


def _sitemap_error(visit: Visit) -> str | None:
    response = visit.response
    body = response.body
    if body.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=BytesIO(body)) as compressed:
                body = compressed.read(_MAX_SITEMAP_BYTES + 1)
        except (OSError, EOFError, zlib.error):
            return "The gzip sitemap could not be decoded."
        if len(body) > _MAX_SITEMAP_BYTES:
            raise FetchError("sitemap_measurement_unavailable")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeError:
        return "Sitemap could not be decoded as UTF-8."
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return "Sitemap contains an unsupported document type declaration."
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, ValueError):
        return "Sitemap XML could not be parsed."
    entry_type = {f"{{{_SITEMAP_NS}}}urlset": "url", f"{{{_SITEMAP_NS}}}sitemapindex": "sitemap"}.get(root.tag)
    if entry_type is None:
        return "Sitemap must declare a supported URL set or sitemap index."
    keys = root.findall(f"{{{_SITEMAP_NS}}}{entry_type}")
    if not keys or len(keys) > 50000:
        return "Sitemap must contain between 1 and 50,000 entries."
    for node in keys:
        location = node.findtext(f"{{{_SITEMAP_NS}}}loc", "").strip()
        try:
            normalize_url(location)
        except FetchError as error:
            if error.reason in {"invalid_url", "unsafe_port", "unsafe_address"}:
                return "Sitemap contains an invalid absolute HTTP URL."
    return None


class Crawler:
    PAGE_LIMIT = 25
    DEPTH_LIMIT = 3
    REQUEST_LIMIT = 90
    BYTE_LIMIT = 12 * 1024 * 1024
    TIME_LIMIT = 95
    REDIRECT_LIMIT = 5
    REFERENCE_LIMIT = 240
    EXTERNAL_REFERENCE_LIMIT = 16
    EXTERNAL_ORIGIN_LIMIT = 8
    SITEMAP_LIMIT = 3

    def __init__(self, url: str, *, max_pages: int = PAGE_LIMIT, transport: PublicTransport | None = None,
                 renderer=None):
        self.seed = normalize_url(url)
        self.max_pages = max(1, min(self.PAGE_LIMIT, max_pages))
        self.transport = transport or PublicTransport()
        self.deadline = time.monotonic() + self.TIME_LIMIT
        self.findings: list[dict] = []
        self.pages: list[dict] = []
        self.checks: dict[tuple[str, str, str | None], dict] = {}
        self.recorded_findings: set[tuple[str, str, str | None]] = set()
        self.skips: Counter[str] = Counter()
        self.requests = 0
        self.downloaded = 0
        seed_host = urlsplit(self.seed).hostname or ""
        self.scope_hosts = {seed_host}
        if ":" not in seed_host and not seed_host.replace(".", "").isdigit():
            self.scope_hosts.update({seed_host.removeprefix("www."), f"www.{seed_host.removeprefix('www.')}"})
        self.robots: dict[str, Robots] = {}
        self.parsed_pages: set[str] = set()
        self.visits: dict[tuple[str, str], Visit | FetchError] = {}
        self.references: dict[Reference, set[str]] = defaultdict(set)
        self.page_metadata: dict[str, tuple[str, str]] = {}
        self.external_origins: set[str] = set()
        self.external_references = 0
        self.reference_limit_reported = False
        self.dynamic_pages = 0
        self.rendered_pages = 0
        self.renderer = renderer
        self.seed_page: str | None = None
        self.observed_at = datetime.now(timezone.utc).isoformat()

    def _scope(self, url: str) -> bool:
        return urlsplit(url).hostname in self.scope_hosts

    def _skip(self, reason: str) -> None:
        self.skips[reason] += 1

    @staticmethod
    def _display_url(url: str) -> dict:
        fields = {"url": redact_url(url)}
        if urlsplit(url).query:
            fields["url_key"] = sha256(url.encode()).hexdigest()
        return fields

    def _identity(self, rule: str, url: str, target: str | None) -> dict:
        row = {"rule": rule, **self._display_url(url)}
        if target is not None:
            if target.startswith(("http://", "https://")):
                row["target"] = redact_url(target)
                if urlsplit(target).query:
                    row["target_key"] = sha256(target.encode()).hexdigest()
            else:
                row["target"] = target
        return row

    def _measured(self, rule: str, url: str, target: str | None = None) -> None:
        self.checks[(rule, url, target)] = self._identity(rule, url, target)

    def _report(self, rule: str, category: str, severity: str, url: str, message: str,
                *, target: str | None = None, evidence: dict | None = None, measured: bool = True) -> None:
        key = (rule, url, target)
        if measured:
            self._measured(rule, url, target)
        if key in self.recorded_findings:
            return
        self.recorded_findings.add(key)
        finding = self._identity(rule, url, target)
        finding.update(category=category, severity=severity, message=message, observed_at=self.observed_at)
        if evidence is not None:
            finding["evidence"] = evidence
        self.findings.append(finding)

    def _get(self, url: str, *, interval: float, max_bytes: int, headers_only: bool = False) -> Response:
        if self.requests >= self.REQUEST_LIMIT:
            raise FetchError("request_budget")
        remaining = self.BYTE_LIMIT - self.downloaded
        if remaining <= 0:
            raise FetchError("byte_budget")
        if time.monotonic() >= self.deadline:
            raise FetchError("time_budget")
        self.requests += 1
        try:
            response = self.transport.get(url, max_bytes=min(max_bytes, remaining - 1), interval=interval,
                                          deadline=self.deadline, headers_only=headers_only)
        except TimeoutError:
            raise FetchError("time_budget") from None
        self.downloaded += len(response.body) + int(response.truncated)
        return response

    def _visit(self, url: str, *, kind: str, robots: bool = True) -> Visit:
        starting_url = url
        visited: set[str] = set()
        redirects: list[int] = []
        limits = {"robots": _MAX_ROBOTS_BYTES, "sitemap": _MAX_SITEMAP_BYTES, "page": _MAX_HTML_BYTES,
                  "image": _MAX_IMAGE_BODY, "render_script": _MAX_RENDER_SCRIPT}
        while url not in visited:
            visited.add(url)
            if len(redirects) > self.REDIRECT_LIMIT:
                raise FetchError("redirect_limit")
            if _INTERACTIVE_PATH.search(unquote(urlsplit(url).path)):
                raise FetchError("interactive_path")
            if (not self._scope(url) and origin(url) not in self.external_origins and kind != "robots"
                    and url != self.seed):
                if len(self.external_origins) >= self.EXTERNAL_ORIGIN_LIMIT:
                    raise FetchError("external_origin_budget")
                self.external_origins.add(origin(url))
            policy = self._robots_for(origin(url)) if robots else Robots()
            if policy.deny_all:
                raise FetchError("robots_policy_unavailable")
            if not policy.allows(url):
                raise FetchError("robots_disallowed")
            response = self._get(url, interval=policy.interval, max_bytes=limits.get(kind, 0),
                                 headers_only=kind not in limits)
            if response.status not in _REDIRECTS:
                return Visit(url, response, tuple(redirects))
            location = response.headers.get("location", "").strip()
            if not location:
                raise FetchError("invalid_redirect")
            if kind == "render_script":
                raise FetchError("render_script_redirect")
            redirects.append(response.status)
            try:
                url = normalize_url(urljoin(url, location))
            except ValueError:
                raise FetchError("invalid_redirect") from None
            if urlsplit(starting_url).scheme == "https" and urlsplit(url).scheme == "http":
                raise FetchError("insecure_redirect")
        raise FetchError("redirect_loop")

    def _robots_for(self, site_origin: str) -> Robots:
        if site_origin in self.robots:
            return self.robots[site_origin]
        url = f"{site_origin}/robots.txt"
        policy = Robots(deny_all=True)
        try:
            visit = self._visit(url, kind="robots", robots=False)
            response = visit.response
            if response.status in _BROKEN:
                policy = Robots()
                if self._scope(url):
                    self._report("robots_unavailable", "seo", "low", url, "Robots.txt was unavailable.",
                                 evidence={"status": response.status})
            elif response.status in range(200, 300) and response.encoding_supported and not response.truncated:
                try:
                    text = response.body.decode("utf-8-sig")
                except UnicodeError:
                    text = ""
                    self._skip("robots_encoding")
                if text.lstrip().startswith("<") or (not text and response.body):
                    if self._scope(url):
                        self._report("robots_invalid", "seo", "medium", url, "Robots.txt did not contain valid UTF-8 robots directives.")
                else:
                    policy = parse_robots(text)
                    if self._scope(url):
                        self._measured("robots_unavailable", url)
                        if policy.invalid_lines:
                            self._report("robots_invalid", "seo", "low", url, "Robots.txt contains malformed directives.",
                                         evidence={"invalid_lines": policy.invalid_lines})
                        else:
                            self._measured("robots_invalid", url)
            else:
                self._skip(_status_reason(response.status) or "robots_unavailable")
        except FetchError as error:
            self._skip(error.reason)
        self.robots[site_origin] = policy
        return policy

    def _cached_visit(self, url: str, kind: str) -> Visit:
        cached = self.visits.get((url, kind))
        if cached is None and kind != "page":
            # Page fetches already establish an anchor destination's status.
            cached = self.visits.get((url, "page")) if kind == "link" else None
        if cached is None:
            try:
                cached = self._visit(url, kind=kind)
            except FetchError as error:
                cached = error
            self.visits[(url, kind)] = cached
        if isinstance(cached, FetchError):
            raise cached
        return cached

    def _normalize_reference(self, base: str, value: str) -> str | None:
        value = value.strip()
        if not value or value.startswith("#") or re.match(r"^(?!https?:)[a-z][a-z0-9+.-]*:", value, re.I):
            return None
        try:
            return normalize_url(urljoin(base, value))
        except (ValueError, FetchError) as error:
            self._skip(error.reason if isinstance(error, FetchError) else "invalid_url")
            return None

    def _reference(self, url: str, kind: str, source: str) -> None:
        key = Reference(url, kind)
        if key in self.references or len(self.references) < self.REFERENCE_LIMIT:
            self.references[key].add(source)
        elif not self.reference_limit_reported:
            self.reference_limit_reported = True
            self._skip("reference_budget")

    def _redirect_check(self, source: str, visit: Visit, target: str | None = None) -> None:
        if len(visit.redirects) > 1:
            self._report("redirect_chain", "performance", "medium", source, "The requested URL used multiple redirects.",
                         target=target, evidence={"redirects": len(visit.redirects), "statuses": list(visit.redirects),
                                                  "destination": redact_url(visit.url)})
        else:
            self._measured("redirect_chain", source, target)

    def _page_checks(self, url: str, content: PageContent, base: str) -> None:
        title = next((value for value in content.titles if value), "")
        description = next((value for value in content.descriptions if value), "")
        self.page_metadata[url] = (title, description)
        for rule, value, label in (("missing_title", title, "title"),
                                   ("missing_meta_description", description, "meta description")):
            if not value:
                self._report(rule, "seo", "medium", url, f"The audited HTML has no non-empty {label}.")
            else:
                self._measured(rule, url)
        headings = content.headings
        skipped = [(previous, current) for previous, current in zip(headings, headings[1:]) if current > previous + 1]
        if headings.count(1) != 1 or headings[0] != 1 or skipped:
            self._report("heading_structure", "seo", "low", url,
                         "The HTML heading structure is missing a single leading H1 or skips a heading level.",
                         evidence={"h1_count": headings.count(1), "levels": headings[:40], "skipped_levels": skipped[:20]})
        else:
            self._measured("heading_structure", url)
        path = urlsplit(url).path
        if len(path) > 120 or "_" in path or re.search(r"[A-Z]", re.sub(r"%[0-9A-F]{2}", "", path)):
            self._report("url_structure", "seo", "low", url,
                         "The URL path is long, contains underscores, or uses uppercase characters.",
                         evidence={"path_length": len(path), "length_threshold": 120})
        else:
            self._measured("url_structure", url)
        missing_alt = defaultdict(list)
        missing_sources = []
        for resource in content.resources:
            if resource.kind != "image":
                continue
            if not resource.source:
                missing_sources.append(resource.element)
            source = self._normalize_reference(base, resource.source) if resource.source else None
            affected = missing_alt[source]
            if not resource.alt_present:
                affected.append(resource.element)
        for source, elements in missing_alt.items():
            if elements:
                self._report("missing_alt", "seo", "medium", url, "An image lacks an alt attribute.", target=source,
                             evidence={"elements": elements[:20], "count": len(elements)})
            else:
                self._measured("missing_alt", url, source)
        if missing_sources:
            self._report("missing_image_source", "technical", "medium", url,
                         "An image lacks a non-empty src or srcset.",
                         evidence={"elements": missing_sources[:20], "count": len(missing_sources)})
        else:
            self._measured("missing_image_source", url)

    def _response_check(self, url: str, response: Response) -> None:
        if response.response_ms >= _SLOW_RESPONSE_MS:
            self._report("slow_response", "performance", "medium", url, "HTTP response headers arrived slowly.",
                         evidence={"response_ms": response.response_ms, "threshold_ms": _SLOW_RESPONSE_MS,
                                   "measurement": "crawler HTTP request through response headers"})
        else:
            self._measured("slow_response", url)

    def _rendered_content(self, visit: Visit, html: str, source: PageContent) -> tuple[PageContent | None, bool]:
        if self.renderer is None or self.dynamic_pages > 2:
            return None, True
        url = visit.url
        base = self._normalize_reference(url, source.base) if source.base else url
        scripts = {}
        attempted = set()
        for resource in source.resources:
            if resource.kind != "script" or not resource.source:
                continue
            target = self._normalize_reference(base or url, resource.source)
            if not target or origin(target) != origin(url) or target in attempted:
                continue
            if len(attempted) == 6:
                break
            attempted.add(target)
            try:
                response = self._cached_visit(target, "render_script").response
            except FetchError:
                continue
            media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if 200 <= response.status < 300 and media in _SCRIPT_MEDIA and response.encoding_supported and not response.truncated:
                scripts[target] = (_html_text(response), media)
        timeout = min(8, self.deadline - time.monotonic())
        if timeout <= 0:
            return None, True
        policy = {name: value for name, value in visit.response.headers.items() if name == "content-security-policy"}
        snapshot = self.renderer(url, html, scripts, policy, timeout=timeout)
        if not snapshot or not snapshot["html"]:
            return None, True
        rendered = PageContent()
        try:
            rendered.feed(snapshot["html"])
            rendered.close()
        except (ValueError, AssertionError):
            return None, True
        if rendered.limited or (not rendered.headings and rendered.text_characters < 80):
            return None, True
        return rendered, snapshot["incomplete"]

    def _page(self, url: str, depth: int, queued: set[str], queue: deque[tuple[str, int]]) -> None:
        try:
            visit = self._cached_visit(url, "page")
        except FetchError as error:
            self._skip(error.reason)
            self.pages.append({**self._display_url(url), "status": None, "outcome": error.reason})
            if error.reason in {"redirect_loop", "invalid_redirect", "tls_certificate_error"}:
                self._report("page_load_error", "technical", "high", url, "The page could not load.",
                             evidence={"outcome": error.reason})
            return
        response = visit.response
        if not self._scope(visit.url):
            self._skip("outside_scope")
            self.pages.append({**self._display_url(url), "status": response.status, "outcome": "outside_scope"})
            return
        if visit.url != url and (visit.url, "page") not in self.visits:
            self.visits[(visit.url, "page")] = Visit(visit.url, response)
        self._redirect_check(url, visit)
        if visit.url in self.parsed_pages:
            return
        row = {**self._display_url(visit.url), "status": response.status, "response_ms": response.response_ms}
        self.pages.append(row)
        reason = _status_reason(response.status)
        if reason:
            row["outcome"] = reason
            self._skip(reason)
        if response.status in _BROKEN or reason == "server_error":
            self._report("page_load_error", "technical", "high", visit.url, "The page returned an HTTP error.",
                         evidence={"status": response.status, "outcome": reason or "missing"}, measured=reason is None)
        if not 200 <= response.status < 300:
            if not reason and response.status not in _BROKEN:
                self._skip("unexpected_http_status")
            return
        self._measured("page_load_error", visit.url)
        if not response.encoding_supported or response.truncated:
            reason = "page_body_limit" if response.truncated else "unsupported_content_encoding"
            row["outcome"] = reason
            self._skip(reason)
            return
        if not _is_html(response):
            self._skip("non_html_page")
            row["outcome"] = "non_html_page"
            return
        html = _html_text(response)
        content = PageContent()
        try:
            content.feed(html)
            content.close()
        except (ValueError, AssertionError):
            self._skip("html_parse_error")
            row["outcome"] = "html_parse_error"
            return
        self.parsed_pages.add(visit.url)
        if self.seed_page is None:
            self.seed_page = visit.url
        self._response_check(visit.url, response)
        unavailable = False
        rendered = None
        if not content.limited and content.script_count and content.text_characters < 80 and not content.headings:
            self.dynamic_pages += 1
            rendered, incomplete = self._rendered_content(visit, html, content)
            if rendered is not None:
                content = rendered
            if incomplete:
                unavailable = True
                outcome = "rendering_unavailable" if rendered is None else "rendering_partial"
                self._skip(outcome)
                row["outcome"] = outcome
            else:
                self.rendered_pages += 1
        base = self._normalize_reference(visit.url, content.base) if content.base else None
        base = base or visit.url
        if content.limited:
            self._skip("html_element_limit")
            row["outcome"] = "html_element_limit"
        elif not unavailable:
            self._page_checks(visit.url, content, base)
            row["title"] = self.page_metadata[visit.url][0][:250]
            row["outcome"] = "rendered" if content is rendered else "checked"
        for resource in content.resources:
            if resource.source:
                target = self._normalize_reference(base, resource.source)
                if target:
                    self._reference(target, resource.kind, visit.url)
        for href in content.links:
            target = self._normalize_reference(base, href)
            if not target:
                continue
            self._reference(target, "link", visit.url)
            if target in queued or not self._scope(target) or _NON_PAGE_EXTENSION.search(urlsplit(target).path):
                continue
            if depth >= self.DEPTH_LIMIT:
                self._skip("depth_budget")
            elif len(queued) < self.REFERENCE_LIMIT:
                queued.add(target)
                queue.append((target, depth + 1))
            else:
                self._skip("reference_budget")

    def _duplicates(self, *, complete: bool) -> None:
        for index, rule, label in ((0, "duplicate_title", "title"), (1, "duplicate_meta_description", "meta description")):
            groups: dict[str, list[str]] = defaultdict(list)
            for url, values in self.page_metadata.items():
                if values[index]:
                    groups[values[index].casefold()].append(url)
                if complete:
                    self._measured(rule, url)
            for urls in groups.values():
                if len(urls) < 2:
                    continue
                for url in urls:
                    self._report(rule, "seo", "medium", url, f"Multiple checked pages share the same {label}.",
                                 evidence={"matching_pages": [redact_url(item) for item in urls if item != url]})

    def _check_reference(self, reference: Reference, sources: set[str]) -> None:
        target, kind = reference.url, reference.kind
        if not self._scope(target) and not (target, kind) in self.visits:
            if self.external_references >= self.EXTERNAL_REFERENCE_LIMIT:
                self._skip("external_reference_budget")
                return
            self.external_references += 1
        try:
            visit = self._cached_visit(target, kind)
        except FetchError as error:
            self._skip(error.reason)
            if kind != "link" and error.reason in {"redirect_loop", "invalid_redirect", "tls_certificate_error"}:
                for source in sorted(sources):
                    self._report("resource_load_error", "technical", "medium", source, "A referenced resource could not load.",
                                 target=target, evidence={"kind": kind, "outcome": error.reason})
            return
        response, status = visit.response, visit.response.status
        reason = _status_reason(status)
        if reason:
            self._skip(reason)
        elif status not in _BROKEN and not 200 <= status < 300:
            self._skip("unexpected_http_status")
            return
        for source in sorted(sources):
            self._redirect_check(source, visit, target)
            if kind == "link":
                if status in _BROKEN:
                    self._report("broken_link", "technical", "high", source, "A linked URL returned a confirmed missing status.",
                                 target=target, evidence={"status": status, "destination": redact_url(visit.url)})
                elif reason is None:
                    self._measured("broken_link", source, target)
                continue
            media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            unexpected_media = media in {"text/html", "application/xhtml+xml"} or (
                kind == "image" and bool(media) and not media.startswith("image/")
                and media not in {"application/octet-stream", "binary/octet-stream"}
            )
            empty_image = (kind == "image" and 200 <= status < 300 and response.encoding_supported
                           and not response.body and not response.truncated)
            if status in _BROKEN or (reason is None and (unexpected_media or empty_image)):
                rule = "broken_image" if kind == "image" else "resource_load_error"
                self._report(rule, "technical", "high", source, "A resource returned a missing status, unexpected media type, or empty image body.",
                             target=target, evidence={"status": status, "media_type": media[:100], "kind": kind,
                                                      "empty_image": empty_image})
            elif reason == "server_error":
                self._report("resource_load_error", "technical", "medium", source, "A resource returned a server error.",
                             target=target, evidence={"status": status, "kind": kind}, measured=False)
            elif reason is None:
                self._measured("resource_load_error", source, target)
                if kind == "image":
                    self._measured("broken_image", source, target)
                    self._image_size(source, target, response)

    def _image_size(self, source: str, target: str, response: Response) -> None:
        observed = len(response.body) + int(response.truncated)
        if observed > _IMAGE_THRESHOLD:
            evidence = {"bytes": observed, "threshold_bytes": _IMAGE_THRESHOLD, "lower_bound": response.truncated}
            dimensions = image_dimensions(response.body)
            if dimensions and all(dimensions):
                evidence.update(width_px=dimensions[0], height_px=dimensions[1])
            self._report("oversized_image", "performance", "medium", source,
                         "An image response exceeded the transfer-size threshold.", target=target, evidence=evidence)
        elif response.encoding_supported and not response.truncated:
            self._measured("oversized_image", source, target)
        else:
            self._skip("image_size_unavailable")

    def _sitemaps(self) -> None:
        if not self.seed_page:
            return
        site_origin = origin(self.seed_page)
        policy = self.robots[site_origin]
        urls = policy.sitemaps or [f"{site_origin}/sitemap.xml"]
        if len(urls) > self.SITEMAP_LIMIT:
            self._skip("sitemap_budget")
        for raw in dict.fromkeys(urls[:self.SITEMAP_LIMIT]):
            try:
                url = normalize_url(raw)
                visit = self._cached_visit(url, "sitemap")
            except FetchError as error:
                self._skip(error.reason)
                if error.reason == "invalid_url":
                    self._report("sitemap_invalid", "seo", "low", f"{site_origin}/robots.txt",
                                 "Robots.txt declares a malformed sitemap URL.")
                continue
            response = visit.response
            if response.status in _BROKEN:
                self._report("sitemap_unavailable", "seo", "low", url, "The sitemap URL was unavailable.",
                             evidence={"status": response.status})
            elif not 200 <= response.status < 300 or not response.encoding_supported or response.truncated:
                self._skip(_status_reason(response.status) or "sitemap_measurement_unavailable")
            else:
                self._measured("sitemap_unavailable", url)
                try:
                    problem = _sitemap_error(visit)
                except FetchError as error:
                    self._skip(error.reason)
                    continue
                if problem:
                    self._report("sitemap_invalid", "seo", "medium", url, problem)
                else:
                    self._measured("sitemap_invalid", url)

    def run(self) -> dict:
        queue = deque([(self.seed, 0)])
        queued = {self.seed}
        page_attempts = 0
        while queue and page_attempts < self.max_pages:
            url, depth = queue.popleft()
            if url in self.parsed_pages:
                continue
            page_attempts += 1
            self._page(url, depth, queued, queue)
        if queue:
            self.skips["page_budget"] += len(queue)
        self._duplicates(complete=not self.skips)
        self._sitemaps()
        references = sorted(self.references, key=lambda ref: ref.kind == "link")
        for reference in references:
            self._check_reference(reference, self.references[reference])
        checked = len(self.page_metadata)
        restricted = {"access_restricted", "rate_limited", "retry_after", "robots_disallowed", "rendering_unavailable",
                      "rendering_partial", "html_element_limit"}
        status = "complete"
        if not checked:
            status = "partial" if self.skips.keys() & restricted or self.findings else "failed"
        elif self.skips:
            status = "partial"
        return {
            "status": status,
            "detector_version": DETECTOR_VERSION,
            "scope_url": redact_url(self.seed),
            "seed_page": redact_url(self.seed_page) if self.seed_page else None,
            "findings": self.findings,
            "pages": self.pages,
            "checks": list(self.checks.values()),
            "coverage": {
                "checked": checked, "skipped": sum(self.skips.values()), "partial": status != "complete",
                "reasons": dict(self.skips), "requests": self.requests, "bytes_downloaded": self.downloaded,
                "page_limit": self.max_pages, "request_limit": self.REQUEST_LIMIT, "depth_limit": self.DEPTH_LIMIT,
                "byte_limit": self.BYTE_LIMIT, "time_limit_seconds": self.TIME_LIMIT, "redirect_limit": self.REDIRECT_LIMIT,
                "rendering": {
                    "status": ("available" if self.rendered_pages == self.dynamic_pages else "partial")
                    if self.rendered_pages else ("not_needed" if self.renderer and not self.dynamic_pages else "unavailable"),
                    "suspected_dynamic_pages": self.dynamic_pages, "rendered_pages": self.rendered_pages,
                },
            },
        }


def crawl(url: str, *, max_pages: int = Crawler.PAGE_LIMIT, origin_guard=None) -> dict:
    """Run an audit with an optional shared per-origin request guard."""
    try:
        renderer = None
        if os.environ.get("AUDIT_RENDER") == "true":
            from .render import render

            renderer = render
        crawler = Crawler(url, max_pages=max_pages, transport=PublicTransport(origin_guard), renderer=renderer)
    except FetchError as error:
        return {"status": "failed", "detector_version": DETECTOR_VERSION, "findings": [], "pages": [], "checks": [],
                "coverage": {"checked": 0, "skipped": 1, "partial": True, "reasons": {error.reason: 1}}}
    return crawler.run()
