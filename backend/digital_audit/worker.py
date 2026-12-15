"""Process queued audits separately from serving HTTP requests."""

import logging
import threading
import time
from functools import partial
from hashlib import sha256

from .config import Settings
from .database import Database
from .pacing import postgres_origin_guard
from .repository import LEASE_SECONDS, Repository


logger = logging.getLogger(__name__)


def analyze(job, *, origin_guard=None):
    from .crawl_transport import redact_url
    from .crawler import crawl
    from .results import enrich

    result = crawl(job["url"], max_pages=job["page_limit"], origin_guard=origin_guard)
    scope_url = redact_url(job["url"])
    result["scope"] = {"url": scope_url, "max_pages": job["page_limit"]}
    if scope_url != job["url"]:
        result["scope"]["url_key"] = sha256(job["url"].encode()).hexdigest()
    return enrich(result, url=job["url"])


def process_one(repository, run=analyze):
    job = repository.claim()
    if job is None:
        return False

    stop_heartbeat = threading.Event()

    def heartbeat():
        while not stop_heartbeat.wait(LEASE_SECONDS / 3):
            try:
                if not repository.renew(job):
                    return
            except Exception:
                logger.exception("Could not renew lease for audit %s", job["id"])

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        result = run(job)
        status = result.get("status")
        if status not in {"complete", "partial", "failed"}:
            status = "partial" if result.get("coverage", {}).get("partial") else "complete"
        failure = "No public page could be measured. See the audit coverage for details." if status == "failed" else None
        if not repository.finish(job, status, result=result, error=failure):
            logger.warning("Discarded results from expired lease on audit %s", job["id"])
    except Exception:
        logger.exception("Audit %s failed", job["id"])
        repository.finish(job, "failed", error="The audit could not finish. Check worker logs or try again.")
    finally:
        stop_heartbeat.set()
        thread.join()
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    database = Database(Settings.from_environment().database_url)
    database.migrate()
    repository = Repository(database)
    run = partial(analyze, origin_guard=postgres_origin_guard(database)) if database.postgres else analyze
    logger.info("Digital Audit worker is ready")
    while True:
        try:
            if process_one(repository, run):
                continue
        except Exception:
            logger.exception("The audit queue is temporarily unavailable")
        time.sleep(1)


if __name__ == "__main__":
    main()
