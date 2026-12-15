from datetime import datetime, timezone
import re
import shutil
import subprocess
import unittest

from digital_audit.reports import report_pdf


def sample_report() -> bytes:
    site = {"name": "Échantillon أعمال (client)", "url": "https://www.example.org/"}
    findings = [
        {
            "id": f"sample-{index}",
            "rule": "broken_link" if index == 0 else "missing_title",
            "category": "technical" if index == 0 else "seo",
            "severity": "critical" if index == 0 else "medium",
            "url": f"https://www.example.org/pages/{index}",
            "target": "https://www.example.org/missing" if index == 0 else None,
            "message": f"Observation for audited page {index}",
            "evidence": {"status_code": 404} if index == 0 else {"title_count": 0},
            "observed_at": "2026-12-15T08:12:00+00:00",
        }
        for index in range(26)
    ]
    result = {
        "score": 72,
        "score_version": "1",
        "category_scores": {"technical": 70, "seo": 58, "performance": 95},
        "coverage": {"checked": 26, "skipped": 2, "partial": True, "reasons": ["page_limit"]},
        "assessment": "The completed checks detected 26 issues.",
        "findings": findings,
        "recommendations": [{"finding_id": "sample-0", "explanation": "Visitors cannot reach this destination.", "action": "Update the link to a working destination."}],
        "recommendation_source": "rule_based",
        "recommendation_status": "not_configured",
        "pagespeed": {"status": "partial", "strategy": "mobile", "metrics": {"largest_contentful_paint_ms": 1200}},
    }
    return report_pdf(site, {"id": "audit-123", "result": result, "completed_at": datetime(2026, 12, 15, 8, 13, tzinfo=timezone.utc)})


class ReportTests(unittest.TestCase):
    def test_multipage_pdf_has_valid_offset_and_metadata(self):
        pdf = sample_report()
        self.assertTrue(pdf.startswith(b"%PDF-1.7"))
        self.assertIn(b"/Author (SM Digital)", pdf)
        count = int(re.search(rb"/Count (\d+)", pdf).group(1))
        self.assertGreater(count, 1)
        offset = int(re.search(rb"startxref\n(\d+)", pdf).group(1))
        self.assertEqual(pdf[offset:offset + 4], b"xref")
        self.assertEqual(pdf.count(b"/Type /Page "), count)

    @unittest.skipUnless(shutil.which("pdftotext"), "pdftotext is unavailable")
    def test_report_sections_and_snapshot_evidence_are_extractable(self):
        text = subprocess.run(["pdftotext", "-", "-"], input=sample_report(), capture_output=True, check=True).stdout.decode()
        for fragment in (
            "Digital Audit", "SM DIGITAL", "Échantillon", "Overall health score", "72 / 100", "Crawl coverage", "Technical findings",
            "SEO findings", "Performance findings", "Critical issues", "Recommended improvements", "15 Dec 2026, 08:13 UTC", "Partial coverage",
            "https://www.example.org/missing", "Status code 404", "1200 ms", "Update the link to a working destination.", "Observation for audited page 25",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, text)
        self.assertTrue("أعمال" in text or "لامعأ" in text)
