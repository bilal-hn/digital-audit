"""Deterministic audit scoring, evidence-based recommendations and run comparison."""

from __future__ import annotations

from hashlib import sha256
import json
import re

from .result_providers import pagespeed, recommendation_plan

SCORE_VERSION = "1"
CATEGORY_WEIGHTS = {"technical": 40, "seo": 35, "performance": 25}
SEVERITY_COST = {"critical": 30, "high": 15, "medium": 7, "low": 3}
RECOMMENDATION_LIMIT = 12
SAMPLING_LIMITS = {
    "page_budget", "depth_budget", "reference_budget", "external_reference_budget", "external_origin_budget",
    "request_budget", "byte_budget", "redirect_limit", "sitemap_budget", "page_body_limit", "html_element_limit",
}
COVERAGE_LIMITS = ("page_limit", "request_limit", "depth_limit", "byte_limit", "time_limit_seconds", "redirect_limit")

# Rule guidance is trusted application content. The model can select how it is
# presented, while the crawler remains the source of all observations.
RULE_GUIDANCE = {
    "broken_link": ("Visitors following this link cannot reach its destination.", "Update the link to a working destination or remove it when the content has been retired."),
    "missing_image": ("The image markup cannot identify an image to display.", "Set a valid source or remove the empty image element."),
    "broken_image": ("Visitors may see an empty or broken image in place of the intended content.", "Restore the image at its expected location or update the source to a working image."),
    "page_load_error": ("Visitors may be unable to load this page.", "Check the failing route and the origin or hosting logs, then verify the page returns a successful response."),
    "resource_load_error": ("A failed asset can affect page behavior or presentation.", "Verify the resource path and host, then check the page again after the resource loads successfully."),
    "missing_title": ("A descriptive title helps visitors and search engines identify the page.", "Add a concise, distinct title that describes the main content of this page."),
    "duplicate_title": ("Identical titles make distinct pages harder to distinguish.", "Write a distinct title for each indexable page with different content."),
    "missing_description": ("A description gives search engines a candidate summary for this page.", "Write a concise description that accurately summarizes the content of this page."),
    "duplicate_description": ("Identical descriptions give search engines less information to distinguish the pages.", "Write a distinct description for each indexable page with different content."),
    "missing_h1": ("A clear main heading helps establish the page topic.", "Use a visible main heading that summarizes the page content."),
    "multiple_h1": ("Multiple main headings can make the section hierarchy harder to follow.", "Review the headings and use subordinate levels for sections beneath the main heading."),
    "heading_order": ("Skipped heading levels can make the document structure harder to navigate.", "Use headings in a nested order that follows the content hierarchy."),
    "heading_structure": ("A consistent heading hierarchy helps visitors navigate the content.", "Review the main heading and use nested heading levels that follow the order of the content."),
    "missing_alt": ("An image without an alt attribute may lack a useful text alternative.", "Add contextual alternative text for informative images and use an empty alt attribute for purely decorative images."),
    "url_structure": ("A readable, consistent URL can make this page easier to identify and share.", "Review the flagged URL pattern and use a stable, descriptive path if it needs to change."),
    "robots_missing": ("A robots.txt file can communicate crawling preferences to compliant crawlers.", "Review the site's crawl policy and serve a valid robots.txt at the origin if directives are needed."),
    "robots_invalid": ("An invalid robots.txt can prevent crawlers from interpreting the intended directives.", "Correct the directives and verify the file is served in plain text at the origin."),
    "sitemap_missing": ("A sitemap helps search engines discover the site's canonical URLs.", "Publish a sitemap of canonical URLs and advertise it in robots.txt."),
    "sitemap_invalid": ("An invalid sitemap can prevent consumers from reading the listed URLs.", "Validate the sitemap structure and verify that it is available at the advertised URL."),
    "slow_response": ("Server response time adds to the time before a visitor can use this page.", "Measure the route again under representative conditions, then review server work, caching and upstream latency."),
    "oversized_image": ("Large image transfers can add load time, especially on slower connections.", "Resize the asset to the display needs, provide responsive variants and compress it appropriately."),
    "redirect_chain": ("Every redirect adds a request before the destination can load.", "Update references to the final canonical URL and consolidate intermediate redirects where possible."),
}

RULE_ALIASES = {
    "page_error": "page_load_error",
    "image_missing_src": "missing_image",
    "missing_image_source": "missing_image",
    "image_broken": "broken_image",
    "title_missing": "missing_title",
    "title_duplicate": "duplicate_title",
    "description_missing": "missing_description",
    "meta_description_missing": "missing_description",
    "missing_meta_description": "missing_description",
    "description_duplicate": "duplicate_description",
    "meta_description_duplicate": "duplicate_description",
    "duplicate_meta_description": "duplicate_description",
    "h1_missing": "missing_h1",
    "h1_multiple": "multiple_h1",
    "heading_skip": "heading_order",
    "robots_unavailable": "robots_missing",
    "sitemap_unavailable": "sitemap_missing",
    "image_missing_alt": "missing_alt",
    "image_oversized": "oversized_image",
    "response_slow": "slow_response",
}

TECHNICAL_RULES = {"broken_link", "missing_image", "broken_image", "page_load_error", "resource_load_error"}
PERFORMANCE_RULES = {"slow_response", "oversized_image", "redirect_chain"}


def _rule_name(rule: str) -> str:
    normalized = re.sub(r"[.-]", "_", rule.lower())
    return RULE_ALIASES.get(normalized, normalized)


def _identity(record: dict) -> tuple[str, str, str]:
    return record["rule"], record.get("url_key") or record["url"], record.get("target_key") or record.get("target") or ""


def _finding_order(finding: dict) -> tuple:
    return -SEVERITY_COST[finding["severity"]], finding["category"], _identity(finding)


def _identified_findings(records: list[dict]) -> list[dict]:
    findings = {}
    for record in sorted(records, key=_finding_order):
        identity = _identity(record)
        if identity not in findings:
            serialized = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
            findings[identity] = {**record, "id": sha256(serialized.encode()).hexdigest()[:24]}
    return list(findings.values())


def _successful(page: dict) -> bool:
    status = page.get("status")
    return type(status) is int and 200 <= status < 300 and page.get("outcome", "checked") in {"checked", "rendered"}


def _check_category(check: dict) -> str | None:
    if check.get("category") in CATEGORY_WEIGHTS:
        return check["category"]
    rule = _rule_name(check["rule"])
    if rule in TECHNICAL_RULES:
        return "technical"
    if rule in PERFORMANCE_RULES:
        return "performance"
    return "seo" if rule in RULE_GUIDANCE else None


def _scoring(result: dict, findings: list[dict]) -> tuple[int | None, dict]:
    pages = result.get("pages", [])
    checks = result.get("checks", [])
    successful = {page.get("url_key") or page["url"] for page in pages if _successful(page)}
    if not (successful or checks or findings):
        return None, dict.fromkeys(CATEGORY_WEIGHTS)
    category_pages = {
        "technical": successful.copy(),
        "seo": successful.copy(),
        "performance": {page.get("url_key") or page["url"] for page in pages if _successful(page) and page.get("response_ms") is not None},
    }
    for check in checks:
        category = _check_category(check)
        if category:
            category_pages[category].add(check.get("url_key") or check["url"])
    scores = {}
    for category, urls in category_pages.items():
        penalties = [finding for finding in findings if finding["category"] == category]
        urls.update(finding.get("url_key") or finding["url"] for finding in penalties)
        if not urls:
            scores[category] = None
            continue
        # Every additional group of five measured source URLs spreads repeated
        # defects across the wider sample. Small audits retain the full cost.
        divisor = max(5, len(urls))
        penalty = round(5 * sum(SEVERITY_COST[item["severity"]] for item in penalties) / divisor)
        scores[category] = max(0, 100 - penalty)
    weights = sum(CATEGORY_WEIGHTS[key] for key, score in scores.items() if score is not None)
    aggregate = sum(CATEGORY_WEIGHTS[key] * score for key, score in scores.items() if score is not None)
    sufficient = result.get("coverage", {}).get("checked") != 0 and bool(successful or findings)
    return round(aggregate / weights) if weights and sufficient else None, scores


def _assessment_facts(score: int | None, findings: list[dict], coverage: dict) -> dict:
    count = len(findings)
    facts = {
        "health": (f"The measured website health score was {score} out of 100." if score is not None else
                   "There was insufficient verified coverage to calculate a website health score."),
        "findings": (f"The completed checks detected {count} {'issue' if count == 1 else 'issues'}." if count else
                     "The completed checks detected no issues."),
    }
    checked = coverage.get("checked")
    if type(checked) is int and 0 <= checked <= 1_000_000:
        facts["pages"] = f"The crawl checked {checked} {'page' if checked == 1 else 'pages'}."
    urgent = sum(finding["severity"] in {"critical", "high"} for finding in findings)
    if urgent:
        facts["priority"] = f"{urgent} high or critical priority {'issue needs' if urgent == 1 else 'issues need'} attention first."
    if coverage.get("partial"):
        facts["coverage"] = "Coverage was partial. Review the skipped checks before drawing site-wide conclusions."
    return facts


# Only these measured fields leave the worker. Omit page titles, arbitrary
# messages, URLs and target-controlled strings, including unexpected enums.
NUMERIC_OBSERVATIONS = {
    "status": (100, 599, "The server returned HTTP {}."),
    "response_ms": (0, 600_000, "The crawler received the response headers in {} ms."),
    "threshold_ms": (0, 600_000, "The response-time threshold for this check was {} ms."),
    "threshold_bytes": (0, 1_000_000_000, "The image transfer threshold was {} bytes."),
    "width_px": (1, 1_000_000, "The measured image width was {} pixels."),
    "height_px": (1, 1_000_000, "The measured image height was {} pixels."),
    "count": (1, 100_000, "The check identified {} affected image elements on the source page."),
    "h1_count": (0, 100_000, "The HTML contained {} level-one headings."),
    "redirects": (0, 100, "The request followed {} redirects."),
    "invalid_lines": (1, 1_000_000, "The crawler counted {} malformed robots.txt directives."),
    "path_length": (0, 100_000, "The URL path contained {} characters."),
}
RESOURCE_KINDS = {"image", "script", "stylesheet"}
VERIFICATION_STEP = "Repeat the check after the change and review the recorded evidence."
ADDITIONAL_REPAIRS = {
    "broken_link": "Review links on the affected source page and replace any retired destination with its current canonical URL.",
    "broken_image": "Check the image source in the affected page markup and verify that it serves a non-empty image.",
    "heading_structure": "Inspect the page outline and correct any skipped levels beneath the main heading.",
    "slow_response": "Profile the affected route and compare its response time before and after any caching change.",
    "oversized_image": "Generate a compressed variant sized for the rendered image and update the responsive image sources.",
    "redirect_chain": "Replace references to the first redirect with a direct link to the verified final destination.",
}


def _finding_material(finding: dict) -> dict:
    rule = _rule_name(finding["rule"])
    impact, repair = RULE_GUIDANCE.get(rule, (
        "This observation needs review within the affected area of the site.",
        "Review the recorded evidence, correct the underlying issue and repeat the check.",
    ))
    raw = finding.get("evidence")
    raw = raw if isinstance(raw, dict) else {}
    rule_label = rule.replace("_", " ") if rule in RULE_GUIDANCE else "audit"
    facts = {"impact": impact, "rule": f"The audit recorded a {finding['severity']} priority {rule_label} finding."}
    measurements = {}
    for key, (minimum, maximum, wording) in NUMERIC_OBSERVATIONS.items():
        value = raw.get(key)
        if type(value) is int and minimum <= value <= maximum:
            measurements[key] = value
            facts[key] = wording.format(value)
    size = raw.get("bytes")
    if type(size) is int and 0 <= size <= 1_000_000_000:
        measurements["bytes"] = size
        measurements["lower_bound"] = raw.get("lower_bound") is True
        qualifier = "at least " if measurements["lower_bound"] else ""
        facts["bytes"] = f"The crawler observed {qualifier}{size} image bytes."
    kind = raw.get("kind")
    if isinstance(kind, str) and kind in RESOURCE_KINDS:
        measurements["kind"] = kind
        facts["kind"] = f"The affected resource was a {kind}."
    matches = raw.get("matching_pages")
    if rule in {"duplicate_title", "duplicate_description"} and isinstance(matches, list) and 0 < len(matches) <= 100:
        measurements["matching_pages"] = len(matches)
        facts["matching_pages"] = f"The crawler found the same metadata on {len(matches)} other checked pages."
    repairs = [repair]
    if rule in ADDITIONAL_REPAIRS:
        repairs.append(ADDITIONAL_REPAIRS[rule])
    return {
        "finding_id": finding["id"], "rule": rule if rule in RULE_GUIDANCE else "other",
        "severity": finding["severity"], "category": finding["category"] if finding["category"] in CATEGORY_WEIGHTS else "other",
        "measurements": measurements, "facts": facts, "repairs": repairs,
    }


def _recommendations(findings: list[dict], score: int | None, coverage: dict) -> dict:
    summary = _assessment_facts(score, findings, coverage)
    material = [_finding_material(item) for item in findings[:RECOMMENDATION_LIMIT]]
    required = [key for key in ("health", "findings", "coverage") if key in summary]
    packet = {
        "audit": {"score": score, "finding_count": len(findings), "partial_coverage": bool(coverage.get("partial")),
                  "pages_checked": coverage.get("checked") if "pages" in summary else None},
        "assessment_facts": summary, "required_assessment_refs": required,
        "findings": material, "verification_step": VERIFICATION_STEP,
    }
    plan, status = recommendation_plan(packet) if material else (None, "no_findings")
    if plan is None:
        recommendations = []
        for item in material:
            facts = item["facts"]
            observation = next((key for key in facts if key not in {"impact", "rule"}), "rule")
            refs = [observation, "impact"]
            recommendations.append({
                "finding_id": item["finding_id"], "explanation": " ".join(facts[key] for key in refs),
                "action": item["repairs"][0], "evidence_refs": refs,
            })
        return {"assessment": " ".join(summary.values()), "recommendations": recommendations,
                "recommendation_source": "rule_based", "recommendation_status": status}
    priorities = {item["finding_id"]: SEVERITY_COST[item["severity"]] for item in material}
    ordered = sorted(plan["recommendations"], key=lambda item: -priorities[item["finding_id"]])
    return {"assessment": " ".join(clause["statement"] for clause in plan["assessment"]),
            "recommendations": [{
                "finding_id": item["finding_id"],
                "explanation": " ".join(clause["statement"] for clause in item["explanation"]),
                "action": " ".join(item["proposed_fix"]),
                "evidence_refs": [clause["evidence_ref"] for clause in item["explanation"]],
            } for item in ordered],
            "recommendation_source": "openai", "recommendation_status": status}


def enrich(result: dict, *, url: str) -> dict:
    """Build the persisted result from measured evidence and optional providers."""
    findings = _identified_findings(result.get("findings", []))
    score, category_scores = _scoring(result, findings)
    coverage = result.get("coverage", {})
    return {
        **result,
        "scope": {"url": result.get("scope_url") or url, **result.get("scope", {})},
        "findings": findings,
        "score": score,
        "score_version": SCORE_VERSION,
        "category_scores": category_scores,
        **_recommendations(findings, score, coverage),
        "pagespeed": pagespeed(result, url),
    }


def _same_rule_version(record: dict | None, finding: dict) -> bool:
    return record is not None and record.get("rule_version") == finding.get("rule_version")


def compare(current: dict, baseline: dict) -> dict:
    """Compare immutable snapshots and resolve only an explicitly passing check."""
    current_findings = {_identity(finding): finding for finding in current.get("findings", [])}
    baseline_findings = {_identity(finding): finding for finding in baseline.get("findings", [])}
    current_checks = {_identity(check): check for check in current.get("checks", []) if check.get("passed", True)}
    baseline_checks = {_identity(check): check for check in baseline.get("checks", []) if check.get("passed", True)}
    current_coverage = current.get("coverage", {})
    baseline_coverage = baseline.get("coverage", {})
    current_pages = {page.get("url_key") or page["url"] for page in current.get("pages", [])}
    baseline_pages = {page.get("url_key") or page["url"] for page in baseline.get("pages", [])}
    def measured_sources(snapshot):
        return {page.get("url_key") or page["url"]: page.get("outcome", "checked")
                for page in snapshot.get("pages", []) if _successful(page)}

    current_sources = measured_sources(current)
    baseline_sources = measured_sources(baseline)
    changed_sources = {key for key in current_sources.keys() & baseline_sources.keys()
                       if current_sources[key] != baseline_sources[key]}

    def comparable_finding(finding):
        source = finding.get("url_key") or finding["url"]
        if source in changed_sources:
            return False
        return (_rule_name(finding["rule"]) not in {"duplicate_title", "duplicate_description"}
                or current_sources == baseline_sources)

    current_opportunities = {key: row.get("rule_version") for key, row in (current_checks | current_findings).items()}
    baseline_opportunities = {key: row.get("rule_version") for key, row in (baseline_checks | baseline_findings).items()}
    current_scope = current.get("scope", {})
    baseline_scope = baseline.get("scope", {})
    current_site = current_scope.get("url_key") or current_scope.get("url")
    baseline_site = baseline_scope.get("url_key") or baseline_scope.get("url")
    same_site = bool(current_site) and current_site == baseline_site
    same_scope = bool(current_scope) and current_scope == baseline_scope
    same_detector = all(current.get(key) == baseline.get(key) for key in ("detector_version", "rule_version"))
    same_policy = (
        bool(current.get("score_version")) and current["score_version"] == baseline.get("score_version")
        and same_detector
    )
    same_categories = {key for key, score in current.get("category_scores", {}).items() if score is not None} == {
        key for key, score in baseline.get("category_scores", {}).items() if score is not None
    }
    partial = bool(current_coverage.get("partial") or baseline_coverage.get("partial"))
    reasons = current_coverage.get("reasons") or {}
    shared_sample = (
        current_coverage.get("partial") and baseline_coverage.get("partial")
        and isinstance(reasons, dict) and bool(reasons)
        and reasons == baseline_coverage.get("reasons") and reasons.keys() <= SAMPLING_LIMITS
    )
    same_coverage = (
        (not partial or shared_sample)
        and all(current_coverage.get(key) == baseline_coverage.get(key) for key in ("checked", "skipped", *COVERAGE_LIMITS))
        and current_sources == baseline_sources and current_pages == baseline_pages
        and current_opportunities == baseline_opportunities and same_categories
    )
    comparable = False
    if not same_scope:
        reason = "The configured audit scopes differ."
    elif not same_detector:
        reason = "The detector versions differ or one audit predates detector versioning."
    elif not same_policy:
        reason = "The scoring policies differ or were unavailable."
    elif current.get("score") is None or baseline.get("score") is None:
        reason = "Both audits need a health score to calculate a score change."
    elif changed_sources:
        reason = "Some pages were measured from server HTML in one run and rendered DOM in the other."
    elif not same_coverage:
        reason = "Differences in measured coverage limit the comparison."
    else:
        comparable = True
        reason = "The score change applies to the shared crawl sample." if partial else None
    result = {
        "comparable": comparable,
        "score_delta": current["score"] - baseline["score"] if comparable else None,
        "reason": reason,
        "new": [],
        "newly_observed": [],
        "recurring": [],
        "resolved": [],
        "unverified": [],
    }
    for identity, finding in current_findings.items():
        previous = baseline_findings.get(identity)
        verified = baseline_checks.get(identity)
        if same_site and same_detector and _same_rule_version(previous, finding):
            result["recurring"].append(finding)
        elif (same_site and same_policy and previous is None and _same_rule_version(verified, finding)
              and comparable_finding(finding)):
            result["new"].append(finding)
        else:
            result["newly_observed"].append(finding)
    for identity, finding in baseline_findings.items():
        present = current_findings.get(identity)
        if same_site and same_detector and _same_rule_version(present, finding):
            continue
        verified = current_checks.get(identity)
        resolved = (same_site and same_policy and present is None and _same_rule_version(verified, finding)
                    and comparable_finding(finding))
        bucket = "resolved" if resolved else "unverified"
        result[bucket].append(finding)
    return result
