import os
import time
from urllib.parse import urlencode
from uuid import uuid4

import pytest

from digital_audit.crawl_transport import FetchError, OriginPacer
from digital_audit.database import Database
from digital_audit.pacing import postgres_origin_guard
from digital_audit.repository import ConflictError, Repository


def check_guard(guard):
    origin = "https://fixture.example"
    with guard(origin, 0.01, time.monotonic() + 3):
        pass
    # A newly discovered larger interval must apply to the recent request.
    with pytest.raises(FetchError, match="time_budget"):
        with guard(origin, 2, time.monotonic() + 0.03):
            pass
    with guard(origin, 2, time.monotonic() + 3) as retry:
        retry(time.time() + 60)
    # A Retry-After promise survives a new caller's shorter interval.
    with pytest.raises(FetchError, match="retry_after"):
        with guard(origin, 0.01, time.monotonic() + 0.03):
            pass
    origin = "https://another.example"
    with guard(origin, 2, time.monotonic() + 3):
        pass
    with pytest.raises(FetchError, match="time_budget"):
        with guard(origin, 0.01, time.monotonic() + 0.03):
            pass


def test_origin_pacing_survives_caller_and_policy_changes(tmp_path):
    check_guard(OriginPacer(str(tmp_path)).acquire)


def test_postgres_queue_and_pacing():
    dsn = os.getenv("DIGITAL_AUDIT_TEST_POSTGRES")
    if not dsn:
        pytest.skip("Set DIGITAL_AUDIT_TEST_POSTGRES to run PostgreSQL integration.")
    import psycopg
    from psycopg import sql

    schema = "audit_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        separator = "&" if "?" in dsn else "?"
        database = Database(dsn + separator + urlencode({"options": f"-c search_path={schema}"}))
        try:
            database.migrate()
            database.migrate()
            with database.transaction(write=True) as connection:
                database.execute(connection, "INSERT INTO workspaces VALUES (?, ?)", ("sm", "SM Digital"))
            repository = Repository(database)
            site = repository.add_website("sm", "Example", "https://example.org/")
            audit_id = repository.enqueue("sm", site["id"], 5)["id"]
            with pytest.raises(ConflictError):
                repository.enqueue("sm", site["id"], 5)
            job = repository.claim()
            assert job["id"] == audit_id
            assert repository.claim() is None
            assert repository.renew(job)
            assert repository.finish(job, "complete", result={"score": 90})
            assert repository.get_audit("sm", audit_id)["score"] == 90
            check_guard(postgres_origin_guard(database))
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
