"""Share per-origin admission across PostgreSQL-backed audit workers."""

import time
from contextlib import contextmanager

from .crawl_transport import FetchError


def postgres_origin_guard(database):
    @contextmanager
    def guard(origin, interval_seconds, deadline_monotonic):
        execute = database.execute
        connection = database.connect()
        try:
            while True:
                remaining = deadline_monotonic - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Crawl deadline reached while waiting for an origin.")
                row = execute(
                    connection,
                    "SELECT pg_try_advisory_lock(hashtextextended(?, 5815)) AS acquired",
                    (origin,),
                ).fetchone()
                connection.commit()
                if row["acquired"]:
                    break
                time.sleep(min(0.25, remaining))
            saved = execute(
                connection, "SELECT last_started, next_request, retry_until FROM origin_pacing WHERE origin=?",
                (origin,),
            ).fetchone()
            now = time.time()
            wait = 0.0
            retry_until = 0.0
            if saved:
                retry_until = saved["retry_until"]
                next_start = max(saved["last_started"] + interval_seconds, saved["next_request"], retry_until)
                wait = max(0.0, next_start - now)
            if time.monotonic() + wait >= deadline_monotonic:
                raise FetchError("retry_after" if retry_until > now else "time_budget")
            connection.commit()
            time.sleep(wait)
            started = time.time()
            execute(
                connection,
                """INSERT INTO origin_pacing (origin, last_started, next_request, retry_until) VALUES (?, ?, ?, ?)
                   ON CONFLICT (origin) DO UPDATE SET last_started=excluded.last_started,
                   next_request=excluded.next_request, retry_until=excluded.retry_until""",
                (origin, started, started + interval_seconds, retry_until),
            )
            connection.commit()

            def record_retry(not_before):
                execute(
                    connection,
                    "UPDATE origin_pacing SET retry_until=GREATEST(retry_until, ?) WHERE origin=?",
                    (not_before, origin),
                )
                connection.commit()

            yield record_retry
        finally:
            # Advisory locks belong to the session and are released even if the process exits.
            connection.close()

    return guard
