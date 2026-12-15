"""Offline SM Digital report rendering with a small PDF text layout."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
import unicodedata

PAGE_WIDTH, PAGE_HEIGHT = 595, 842
MARGIN = 48
INK = (0.11, 0.16, 0.23)
MUTED = (0.32, 0.39, 0.48)
TEAL = (0.04, 0.39, 0.38)
RULE_COLOR = (0.81, 0.86, 0.89)
SEVERITY_COLORS = {"critical": (0.61, 0.10, 0.15), "high": (0.61, 0.23, 0.09)}
CATEGORY_NAMES = {"seo": "SEO findings", "technical": "Technical findings", "performance": "Performance findings"}
METRIC_NAMES = {
    "largest_contentful_paint_ms": ("Largest Contentful Paint", "ms"),
    "first_contentful_paint_ms": ("First Contentful Paint", "ms"),
    "cumulative_layout_shift": ("Cumulative Layout Shift", ""),
    "total_blocking_time_ms": ("Total Blocking Time", "ms"),
    "speed_index_ms": ("Speed Index", "ms"),
}


def _clean(value: object) -> str:
    return " ".join("".join(
        char for char in str(value) if unicodedata.category(char) not in {"Cc", "Cf"} or char.isspace()
    ).split())


def _color(rgb: tuple) -> str:
    return " ".join(str(component) for component in rgb)


def _text(x: int, y: int, value: str, size: int, bold: bool, color: tuple) -> str:
    font = "B" if bold else "R"
    # Hex strings eliminate PDF operator escaping. ActualText retains the original
    # Unicode in the extraction layer when a base PDF font lacks a glyph.
    displayed = value.encode("cp1252", "replace").hex()
    actual = "feff" + value.encode("utf-16-be", errors="replace").hex()
    return (
        f"/Span <</ActualText <{actual}>>> BDC\n"
        f"BT /{font} {size} Tf {_color(color)} rg 1 0 0 1 {x} {y} Tm <{displayed}> Tj ET\nEMC"
    )


def _width(value: str, size: int) -> float:
    # Conservative widths for Helvetica and Helvetica Bold, including fallback.
    narrow = " ilI.,:;!|'`fjrt()[]"
    wide = "mwMW@%&"
    return sum(0.42 if char in narrow else 1.02 if char in wide else 0.82 if char.isupper() else 0.68 for char in value) * size


def _wrapped(text: object, size: int, inset: int) -> list[str]:
    width = PAGE_WIDTH - 2 * MARGIN - inset
    lines = []
    line = ""
    for word in _clean(text).split():
        candidate = f"{line} {word}" if line else word
        if _width(candidate, size) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
        line = ""
        for char in word:
            if _width(line + char, size) > width:
                lines.append(line)
                line = ""
            line += char
    if line:
        lines.append(line)
    return lines


class _Report:
    def __init__(self):
        self.pages: list[list[str]] = []
        self.new_page()

    def new_page(self):
        self.pages.append([
            _text(MARGIN, 794, "SM DIGITAL", 12, True, TEAL),
            _text(457, 794, "WEBSITE AUDIT", 9, True, MUTED),
            f"{_color(RULE_COLOR)} RG 0.6 w {MARGIN} 780 m {PAGE_WIDTH - MARGIN} 780 l S",
        ])
        self.y = 744

    def reserve(self, height: int):
        if self.y - height < 65:
            self.new_page()

    def paragraph(self, value: object, *, size: int = 10, bold: bool = False, color: tuple = INK, inset: int = 0):
        lines = _wrapped(value, size, inset)
        leading = size + 5
        if lines:
            self.reserve(leading * min(2, len(lines)))
        for line in lines:
            self.reserve(leading)
            self.pages[-1].append(_text(MARGIN + inset, self.y, line, size, bold, color))
            self.y -= leading

    def heading(self, title: str):
        self.reserve(112)
        self.y -= 15
        self.paragraph(title, size=16, bold=True, color=TEAL)
        self.y -= 5

    def finding(self, finding: dict):
        severity = finding.get("severity", "")
        rule_title = re.sub(r"[_.-]", " ", finding.get("rule", "Finding")).capitalize()
        details = [f"Source URL  {finding.get('url', 'Unavailable')}"]
        if finding.get("target"):
            details.append(f"Target  {finding['target']}")
        evidence = finding.get("evidence")
        if isinstance(evidence, dict):
            for label, observed in evidence.items():
                value = json.dumps(observed, ensure_ascii=False) if isinstance(observed, (dict, list)) else observed
                details.append(f"{label.replace('_', ' ').capitalize()}  {value}")
        elif evidence:
            details.append(f"Evidence  {evidence}")
        if finding.get("observed_at"):
            details.append(f"Observed  {_date(finding['observed_at'])}")
        if finding.get("id"):
            details.append(f"Finding ID  {finding['id']}")
        message = finding.get("message") or ""
        height = 25 + 15 * len(_wrapped(message, 10, 10)) + 14 * sum(len(_wrapped(detail, 9, 10)) for detail in details)
        self.reserve(height if height < 670 else 64)
        self.paragraph(f"{severity.upper()}  /  {rule_title}", size=11, bold=True, color=SEVERITY_COLORS.get(severity, INK))
        self.paragraph(message, inset=10)
        for detail in details:
            self.paragraph(detail, size=9, color=MUTED, inset=10)
        self.y -= 9

    def finish(self) -> bytes:
        for number, page in enumerate(self.pages, 1):
            page.extend([
                f"{_color(RULE_COLOR)} RG 0.6 w {MARGIN} 51 m {PAGE_WIDTH - MARGIN} 51 l S",
                _text(MARGIN, 33, "Digital Audit  /  SM Digital", 8, False, MUTED),
                _text(476, 33, f"Page {number} of {len(self.pages)}", 8, False, MUTED),
            ])
        return _pdf(self.pages)


def _pdf(pages: list[list[str]]) -> bytes:
    regular = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    bold = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    page_refs = " ".join(f"{5 + index * 2} 0 R" for index in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Lang (en) >>",
        f"<< /Type /Pages /Kids [{page_refs}] /Count {len(pages)} >>".encode(),
        regular,
        bold,
    ]
    for index, lines in enumerate(pages):
        stream = "\n".join(lines).encode("ascii")
        content_id = 6 + index * 2
        objects.append((
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
            f"/Resources << /Font << /R 3 0 R /B 4 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode())
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    info_id = len(objects) + 1
    objects.append(b"<< /Title (Digital Audit) /Author (SM Digital) /Subject (Website health assessment) >>")
    output = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, item in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + item + b"\nendobj\n")
    start = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R /Info {info_id} 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return bytes(output)


def _date(value: object) -> str:
    if not value:
        return "Unavailable"
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def _score(value: int | None) -> str:
    return "Unavailable" if value is None else f"{value} / 100"


def _coverage(report: _Report, result: dict):
    coverage = result.get("coverage") or {}
    scope = result.get("scope") or {}
    report.heading("Crawl coverage")
    checked, skipped = coverage.get("checked"), coverage.get("skipped")
    if checked is not None:
        report.paragraph(f"Pages checked  {checked}")
    if skipped is not None:
        report.paragraph(f"Pages or checks skipped  {skipped}")
    for key, label in (("requests", "Requests"), ("page_limit", "Page limit"), ("request_limit", "Request limit"), ("depth_limit", "Depth limit"), ("bytes_downloaded", "Bytes downloaded")):
        if coverage.get(key) is not None:
            report.paragraph(f"{label}  {coverage[key]}")
    if scope.get("max_pages") is not None and coverage.get("page_limit") is None:
        report.paragraph(f"Page limit  {scope['max_pages']}")
    if coverage.get("partial"):
        report.paragraph("Partial coverage", bold=True)
    reasons = coverage.get("reasons") or coverage.get("limits") or []
    if isinstance(reasons, dict):
        reasons = [f"{label.replace('_', ' ')} ({count})" for label, count in reasons.items()]
    if isinstance(reasons, str):
        reasons = [reasons]
    for reason in reasons:
        report.paragraph(str(reason).replace("_", " "), inset=10)
    rendering = coverage.get("rendering") or result.get("rendering")
    if isinstance(rendering, dict):
        rendering = rendering.get("status")
    if rendering:
        report.paragraph(f"Browser rendering  {str(rendering).replace('_', ' ')}")


def _lab(report: _Report, result: dict):
    lab = result.get("pagespeed") or {}
    report.paragraph("Google PageSpeed Insights", bold=True)
    status = str(lab.get("status", "unavailable")).replace("_", " ")
    report.paragraph(f"Lab sample  {status.capitalize()} ({lab.get('strategy', 'mobile')})", inset=10)
    if lab.get("reason"):
        report.paragraph(lab["reason"], inset=10)
    if lab.get("measured_at"):
        report.paragraph(f"Measured  {_date(lab['measured_at'])}", inset=10)
    if lab.get("lighthouse_version"):
        report.paragraph(f"Lighthouse version  {lab['lighthouse_version']}", inset=10)
    if lab.get("performance_score") is not None:
        report.paragraph(f"Lighthouse performance score  {_score(lab['performance_score'])}", inset=10)
    metrics = lab.get("metrics") or {}
    for key, (name, unit) in METRIC_NAMES.items():
        if key in metrics:
            report.paragraph(f"{name}  {metrics[key]} {unit}", inset=10)


def report_pdf(site: dict, audit: dict) -> bytes:
    """Render a client report solely from the saved audit and site data."""
    report = _Report()
    result = audit.get("result") or {}
    findings = result.get("findings") or []
    scope = result.get("scope") or {}
    site_url = scope.get("url") or site.get("url") or "Unavailable"
    name = scope.get("name") or site.get("name") or site.get("label") or site_url
    date = audit.get("completed_at") or audit.get("finished_at") or audit.get("started_at") or audit.get("created_at")
    report.paragraph("Digital Audit", size=29, bold=True)
    report.paragraph(name, size=17, bold=True)
    if site_url != name:
        report.paragraph(site_url, color=MUTED)
    report.paragraph(f"Audit date  {_date(date)}", color=MUTED)
    if audit.get("id"):
        report.paragraph(f"Audit ID  {audit['id']}", size=9, color=MUTED)
    report.heading("Overall health score")
    report.paragraph(_score(result.get("score", audit.get("score"))), size=26, bold=True)
    if result.get("score_version") is not None:
        report.paragraph(f"Scoring policy  v{result['score_version']}", color=MUTED)
    if result.get("assessment"):
        report.paragraph(result["assessment"])
    _coverage(report, result)
    report.heading("Critical issues")
    critical = [finding for finding in findings if finding.get("severity") == "critical"]
    if not critical:
        report.paragraph("No critical issues were detected in the completed checks.")
    for finding in critical:
        report.finding(finding)

    scores = result.get("category_scores") or {}
    for category, title in CATEGORY_NAMES.items():
        report.heading(title)
        report.paragraph(f"Category score  {_score(scores.get(category))}", size=12, bold=True)
        category_findings = [finding for finding in findings if finding.get("category") == category]
        if not category_findings:
            message = "No scored observations were available for this category."
            if scores.get(category) is not None:
                message = "No issues were detected in the completed checks for this category."
            report.paragraph(message)
        for finding in category_findings:
            report.finding(finding)
        if category == "performance":
            _lab(report, result)

    report.heading("Recommended improvements")
    recommendations = result.get("recommendations") or []
    if not recommendations:
        report.paragraph("No recommendations were generated for this audit.")
    else:
        source = "AI-assisted" if result.get("recommendation_source") == "openai" else "Rule-based"
        report.paragraph(f"Recommendation source  {source}", color=MUTED)
        status = result.get("recommendation_status")
        if status and status != "available":
            report.paragraph(f"AI recommendations  {status.replace('_', ' ').capitalize()}", color=MUTED)
    by_id = {finding["id"]: finding for finding in findings if "id" in finding}
    for recommendation in recommendations:
        finding_id = recommendation.get("finding_id")
        finding = by_id.get(finding_id, {})
        rule = re.sub(r"[_.-]", " ", finding.get("rule", "Finding")).capitalize()
        report.reserve(60)
        report.paragraph(f"{rule}  /  {finding_id}", bold=True)
        report.paragraph(recommendation.get("explanation", ""), inset=10)
        report.paragraph(recommendation.get("action", ""), inset=10)
        report.y -= 9
    return report.finish()
