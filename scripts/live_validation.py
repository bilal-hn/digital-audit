"""Record conservative Digital Audit smoke runs against reviewed public URLs."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from digital_audit.crawl_transport import normalize_url, redact_url
from digital_audit.database import Database
from digital_audit.reports import report_pdf
from digital_audit.repository import Repository
from digital_audit.results import compare
from digital_audit.worker import process_one


def collect(urls, output, repository, page_limit):
    checked_hosts = set()
    sites = {}
    baselines = {}
    for url in urls:
        host = urlsplit(url).hostname
        if url not in sites:
            sites[url] = repository.add_website("validation", host, url)
        run = repository.enqueue("validation", sites[url]["id"], page_limit)
        process_one(repository)
        audit = repository.get_audit("validation", run["id"])
        audit["url"] = redact_url(audit["url"])
        result = audit["result"] or {}
        coverage = result.get("coverage", {})
        tag = f"{host.replace(':', '_')}-{audit['id'][:8]}"
        (output / f"{tag}.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        if coverage.get("checked"):
            checked_hosts.add(host.removeprefix("www."))
            (output / f"{tag}.pdf").write_bytes(report_pdf({"name": host, "url": audit["url"]}, audit))
            if url in baselines:
                comparison = compare(result, baselines[url]["result"])
                (output / f"{tag}-comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2),
                                                                encoding="utf-8")
            baselines[url] = audit
        summary = Counter(finding["category"] for finding in result.get("findings", []))
        print(json.dumps({"host": host, "audit_id": audit["id"], "status": audit["status"],
                          "pages_checked": coverage.get("checked", 0), "reasons": coverage.get("reasons"),
                          "findings": summary}), flush=True)
    print(f"Distinct domains with measured HTML pages: {len(checked_hosts)}")
    return 0 if len(checked_hosts) >= 5 else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="+", help="Public URLs whose crawl rules and usage policy were reviewed")
    parser.add_argument("--output", type=Path, default=Path("artifacts/live-validation"))
    parser.add_argument("--max-pages", type=int, choices=range(1, 6), default=5)
    args = parser.parse_args()
    urls = [normalize_url(value) for value in args.url]
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="digital-audit-validation-") as directory:
        database = Database(f"sqlite:///{directory}/validation.sqlite3")
        database.migrate()
        with database.transaction(write=True) as connection:
            database.execute(connection, "INSERT INTO workspaces (id, name) VALUES (?, ?)",
                             ("validation", "Public validation"))
        return collect(urls, args.output, Repository(database), args.max_pages)


if __name__ == "__main__":
    raise SystemExit(main())
