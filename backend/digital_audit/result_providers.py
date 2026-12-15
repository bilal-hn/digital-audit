"""Bounded HTTP clients for optional audit enrichment."""

from __future__ import annotations

from datetime import datetime, timezone
import http.client
import ipaddress
import json
import math
import os
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

OPENAI_ENDPOINT = "https://api.openai.com/v1/responses"
PAGESPEED_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
METRICS = {
    "largest-contentful-paint": "largest_contentful_paint_ms",
    "first-contentful-paint": "first_contentful_paint_ms",
    "cumulative-layout-shift": "cumulative_layout_shift",
    "total-blocking-time": "total_blocking_time_ms",
    "speed-index": "speed_index_ms",
}


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Provider requests may include a credential and always use a fixed host.
        return None


def _request_json(request: Request, *, timeout: int, maximum: int) -> dict:
    opener = build_opener(_RejectRedirects())
    with opener.open(request, timeout=timeout) as response:
        payload = response.read(maximum + 1)
    if len(payload) > maximum:
        raise ValueError("Provider response exceeded the size limit")
    parsed = json.loads(payload)
    if not isinstance(parsed, dict):
        raise ValueError("Provider response must be a JSON object")
    return parsed


def _object_schema(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _recommendation_schema(ids: list[str]) -> dict:
    text = {"type": "string"}
    clauses = {"type": "array", "items": _object_schema({"evidence_ref": text, "statement": text})}
    return _object_schema({
        "assessment": clauses,
        "recommendations": {"type": "array", "items": _object_schema({
            "finding_id": {"type": "string", "enum": ids},
            "explanation": clauses,
            "proposed_fix": {"type": "array", "items": text},
        })},
    })


def _verified_clauses(clauses, facts: dict, *, maximum: int) -> set[str]:
    if not isinstance(clauses, list) or not 1 <= len(clauses) <= maximum:
        return set()
    seen = set()
    for clause in clauses:
        if not isinstance(clause, dict) or set(clause) != {"evidence_ref", "statement"}:
            return set()
        ref = clause["evidence_ref"]
        if not isinstance(ref, str) or ref not in facts or ref in seen or clause["statement"] != facts[ref]:
            return set()
        seen.add(ref)
    return seen


def _plan_from_response(response: dict, packet: dict) -> dict | None:
    if not isinstance(response, dict) or response.get("status") != "completed" or not isinstance(response.get("output"), list):
        return None
    content = []
    for item in response["output"]:
        if isinstance(item, dict) and item.get("type") == "message" and isinstance(item.get("content"), list):
            content.extend(item["content"])
    if len(content) != 1 or not isinstance(content[0], dict) or content[0].get("type") != "output_text":
        return None
    try:
        plan = json.loads(content[0].get("text"))
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(plan, dict) or set(plan) != {"assessment", "recommendations"}:
        return None
    summary_refs = _verified_clauses(plan["assessment"], packet["assessment_facts"], maximum=6)
    if not set(packet["required_assessment_refs"]) <= summary_refs:
        return None
    expected = {item["finding_id"]: item for item in packet["findings"]}
    recommendations = plan["recommendations"]
    if not isinstance(recommendations, list) or len(recommendations) != len(expected):
        return None
    for item in recommendations:
        if not isinstance(item, dict) or set(item) != {"finding_id", "explanation", "proposed_fix"}:
            return None
        finding_id = item["finding_id"]
        if not isinstance(finding_id, str) or finding_id not in expected:
            return None
        finding = expected.pop(finding_id)
        facts = finding["facts"]
        refs = _verified_clauses(item["explanation"], facts, maximum=4)
        measurements = set(facts) - {"impact", "rule"}
        if "impact" not in refs or not refs.intersection(measurements or {"rule"}):
            return None
        actions = item["proposed_fix"]
        if not isinstance(actions, list) or not 1 <= len(actions) <= 2 or actions[0] not in finding["repairs"]:
            return None
        if len(actions) == 2 and actions[1] != packet["verification_step"]:
            return None
    return plan


def recommendation_plan(packet: dict) -> tuple[dict | None, str]:
    """Compose a cited assessment and proposed fixes within verified evidence."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        return None, "not_configured"
    ids = [item["finding_id"] for item in packet["findings"]]
    model = os.environ.get("OPENAI_MODEL", "").strip() or "gpt-6.2-sol"
    payload = {
        "model": model,
        "store": False,
        "instructions": (
            "Compose a client-facing audit assessment and an ordered remediation plan. Use only the supplied "
            "verified fact sentences and repair steps. Each assessment or explanation clause must use the exact "
            "statement for its evidence_ref, drawn from assessment_facts or the current finding's facts respectively. "
            "Select and sequence the assessment clauses to convey score, priority and coverage. Include all "
            "required_assessment_refs. Include every finding exactly once, in repair priority order within severity. "
            "Explain each finding with its impact plus its most useful measured fact(s), up to four clauses. "
            "Use rule as evidence only when there are no measurements. Propose the most appropriate repair from "
            "the finding's repairs. Optionally append verification_step. Copy sentences verbatim so each statement "
            "can be independently verified. Never add a cause, observation, action, or metric."
        ),
        "input": json.dumps(packet, separators=(",", ":")),
        "max_output_tokens": 6000,
        "text": {"format": {
            "type": "json_schema",
            "name": "audit_recommendation_plan",
            "strict": True,
            "schema": _recommendation_schema(ids),
        }},
    }
    if model.startswith("gpt-6.2-sol"):
        payload["reasoning"] = {"effort": "medium"}
    request = Request(OPENAI_ENDPOINT, data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    })
    try:
        response = _request_json(request, timeout=20, maximum=256 * 1024)
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        return None, "unavailable"
    plan = _plan_from_response(response, packet)
    return (plan, "available") if plan else (None, "invalid_response")


def _pagespeed_identity(url: str) -> tuple | None:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if parsed.scheme not in {"http", "https"} or not host:
            return None
        if parsed.username is not None or parsed.password is not None or "?" in url or "#" in url:
            return None
        if port is not None and port != (443 if parsed.scheme == "https" else 80):
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address:
            if not address.is_global or address.is_multicast:
                return None
        else:
            host = host.encode("idna").decode().rstrip(".")
            if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*", host):
                return None
            if host.endswith((".localhost", ".local", ".internal", ".test", ".invalid", ".example", ".onion")):
                return None
        return parsed.scheme, host, parsed.path or "/"
    except (ValueError, UnicodeError):
        return None


def _number(value: object) -> float | None:
    if type(value) in {int, float} and 0 <= value <= 1_000_000_000 and math.isfinite(value):
        return float(value)
    return None


def pagespeed(result: dict, url: str) -> dict:
    """Run one mobile lab sample for the successfully audited public seed URL."""
    baseline = {"strategy": "mobile", "provider": "Google PageSpeed Insights"}
    key = os.environ.get("PAGESPEED_API_KEY", "").strip()
    if not key:
        return {**baseline, "status": "not_configured"}
    reasons = result.get("coverage", {}).get("reasons") or {}
    if isinstance(reasons, dict) and reasons.keys() & {"rate_limited", "retry_after"}:
        return {**baseline, "status": "ineligible", "reason": "Lab sampling was deferred after a crawl rate limit."}
    scope_identity = _pagespeed_identity(url)
    seed = result.get("seed_page") or url
    identity = _pagespeed_identity(seed) if isinstance(seed, str) else None
    eligible_page = next((
        page for page in result.get("pages", [])
        if page.get("url") == seed and type(page.get("status")) is int and 200 <= page["status"] < 300
        and page.get("outcome", "checked") in {"checked", "rendered"} and not page.get("url_key")
    ), None)
    if (
        not scope_identity or not identity or scope_identity[1].removeprefix("www.") != identity[1].removeprefix("www.")
        or eligible_page is None
        or _pagespeed_identity(eligible_page.get("final_url") or seed) != identity
    ):
        return {**baseline, "status": "ineligible", "reason": "No verified, eligible crawl seed URL was available for a lab sample."}
    baseline.update({"url": seed, "measured_at": datetime.now(timezone.utc).isoformat()})
    query = urlencode({"url": seed, "strategy": "mobile", "category": "performance", "key": key})
    request = Request(f"{PAGESPEED_ENDPOINT}?{query}", headers={"Accept": "application/json"})
    try:
        data = _request_json(request, timeout=35, maximum=5 * 1024 * 1024)
    except (OSError, ValueError, http.client.HTTPException):
        return {**baseline, "status": "unavailable", "reason": "The provider request could not be completed."}
    lighthouse = data.get("lighthouseResult")
    if not isinstance(lighthouse, dict) or lighthouse.get("runtimeError"):
        return {**baseline, "status": "unavailable", "reason": "Lighthouse did not return a completed lab measurement."}
    final_url = lighthouse.get("finalDisplayedUrl") or lighthouse.get("finalUrl")
    if not isinstance(final_url, str) or _pagespeed_identity(final_url) != identity:
        return {**baseline, "status": "unavailable", "reason": "The lab sample did not measure the verified crawl seed URL."}
    categories = lighthouse.get("categories")
    performance = categories.get("performance") if isinstance(categories, dict) else None
    category_score = _number(performance.get("score")) if isinstance(performance, dict) else None
    if category_score is not None and category_score <= 1:
        baseline["performance_score"] = round(category_score * 100)
    audits = lighthouse.get("audits")
    metrics = {}
    for key, label in METRICS.items():
        audit = audits.get(key) if isinstance(audits, dict) else None
        value = _number(audit.get("numericValue")) if isinstance(audit, dict) else None
        if value is not None:
            metrics[label] = round(value, 3 if key == "cumulative-layout-shift" else 1)
    if not metrics and "performance_score" not in baseline:
        return {**baseline, "status": "unavailable", "reason": "Lighthouse returned no usable performance metrics."}
    complete = len(metrics) == len(METRICS) and "performance_score" in baseline
    version = lighthouse.get("lighthouseVersion")
    if isinstance(version, str) and re.fullmatch(r"\d+(?:\.\d+){1,3}", version):
        baseline["lighthouse_version"] = version
    return {**baseline, "status": "available" if complete else "partial", "metrics": metrics}
