"""Workspace-scoped website and audit records, plus atomic worker leases."""

import json
import secrets
from datetime import timedelta
from uuid import uuid4

from .identity import timestamp


MAX_ATTEMPTS = 3
LEASE_SECONDS = 45
HISTORY_PAGE_SIZE = 50


class ConflictError(Exception):
    pass


class Repository:
    def __init__(self, database):
        self.db = database
        self.execute = database.execute

    @staticmethod
    def website(row):
        record = dict(row)
        record["archived"] = bool(record["archived"])
        return record

    @staticmethod
    def audit(row, include_result=False):
        record = {key: row[key] for key in (
            "id", "website_id", "url", "status", "created_at", "finished_at", "score", "error"
        )}
        record["has_result"] = bool(row["has_result"]) if "has_result" in row.keys() else row["result"] is not None
        if include_result:
            record["result"] = json.loads(row["result"]) if row["result"] is not None else None
        return record

    def websites(self, workspace):
        with self.db.transaction() as connection:
            rows = self.execute(
                connection, "SELECT * FROM websites WHERE workspace_id=? ORDER BY archived, created_at DESC",
                (workspace,),
            ).fetchall()
        return [self.website(row) for row in rows]

    def add_website(self, workspace, name, url):
        with self.db.transaction(write=True) as connection:
            row = self.execute(
                connection,
                """INSERT INTO websites (id, workspace_id, name, url, created_at)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT (workspace_id, url) DO NOTHING RETURNING *""",
                (str(uuid4()), workspace, name, url, timestamp()),
            ).fetchone()
        if row is None:
            raise ConflictError("This website URL is already in your workspace.")
        return self.website(row)

    def _site(self, connection, workspace, site_id, *, lock=False):
        suffix = " FOR UPDATE" if lock and self.db.postgres else ""
        return self.execute(
            connection, "SELECT * FROM websites WHERE workspace_id=? AND id=?" + suffix,
            (workspace, site_id),
        ).fetchone()

    def edit_website(self, workspace, site_id, changes):
        with self.db.transaction(write=True) as connection:
            old = self._site(connection, workspace, site_id, lock=True)
            if old is None:
                return None
            url = changes.get("url", old["url"])
            try:
                row = self.execute(
                    connection, "UPDATE websites SET name=?, url=?, archived=? WHERE id=? RETURNING *",
                    (changes.get("name", old["name"]), url, int(changes.get("archived", old["archived"])), site_id),
                ).fetchone()
            except Exception as exc:
                if getattr(exc, "sqlstate", None) == "23505" or getattr(exc, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_UNIQUE":
                    raise ConflictError("This website URL is already in your workspace.") from exc
                raise
        return self.website(row)

    def history(self, workspace, site_id, before=None):
        with self.db.transaction() as connection:
            if self._site(connection, workspace, site_id) is None:
                return None
            condition = ""
            parameters = [site_id]
            if before:
                cursor = self.execute(
                    connection, "SELECT created_at FROM audits WHERE website_id=? AND id=?", (site_id, before),
                ).fetchone()
                if not cursor:
                    return None
                condition = " AND (created_at<? OR (created_at=? AND id<?))"
                parameters.extend((cursor["created_at"], cursor["created_at"], before))
            parameters.append(HISTORY_PAGE_SIZE)
            rows = self.execute(
                connection,
                """SELECT id, website_id, url, status, created_at, finished_at, score, error,
                          result IS NOT NULL AS has_result FROM audits WHERE website_id=?"""
                + condition + " ORDER BY created_at DESC, id DESC LIMIT ?",
                parameters,
            ).fetchall()
        return [self.audit(row) for row in rows]

    def enqueue(self, workspace, site_id, max_pages):
        with self.db.transaction(write=True) as connection:
            site = self._site(connection, workspace, site_id, lock=True)
            if site is None:
                return None
            if site["archived"]:
                raise ConflictError("Restore this website before starting an audit.")
            row = self.execute(
                connection,
                """INSERT INTO audits (id, website_id, url, website_name, page_limit, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'queued', ?) ON CONFLICT DO NOTHING RETURNING *""",
                (str(uuid4()), site_id, site["url"], site["name"], max_pages, timestamp()),
            ).fetchone()
            if row is None:
                raise ConflictError("An audit for this website is already queued or running.")
        return self.audit(row)

    def get_audit(self, workspace, audit_id):
        with self.db.transaction() as connection:
            row = self.execute(
                connection,
                """SELECT a.* FROM audits a JOIN websites w ON w.id=a.website_id
                   WHERE w.workspace_id=? AND a.id=?""",
                (workspace, audit_id),
            ).fetchone()
        if row is None:
            return None
        audit = self.audit(row, include_result=True)
        audit["website_name"] = row["website_name"]
        return audit

    def claim(self):
        now = timestamp()
        lease_until = timestamp(timedelta(seconds=LEASE_SECONDS))
        token = secrets.token_hex(16)
        suffix = " FOR UPDATE SKIP LOCKED" if self.db.postgres else ""
        with self.db.transaction(write=True) as connection:
            self.execute(
                connection,
                """UPDATE audits SET status='failed', error='The audit worker stopped before finishing.',
                   finished_at=?, lease_token=NULL, lease_until=NULL
                   WHERE status='running' AND lease_until<=? AND attempts>=?""",
                (now, now, MAX_ATTEMPTS),
            )
            row = self.execute(
                connection,
                """SELECT id FROM audits WHERE attempts<? AND
                   (status='queued' OR (status='running' AND lease_until<=?))
                   ORDER BY created_at LIMIT 1""" + suffix,
                (MAX_ATTEMPTS, now),
            ).fetchone()
            if row is None:
                return None
            job = self.execute(
                connection,
                """UPDATE audits SET status='running', attempts=attempts+1, lease_token=?, lease_until=?
                   WHERE id=? RETURNING *""",
                (token, lease_until, row["id"]),
            ).fetchone()
        return dict(job)

    def renew(self, job):
        with self.db.transaction(write=True) as connection:
            change = self.execute(
                connection,
                """UPDATE audits SET lease_until=? WHERE id=? AND status='running'
                   AND lease_token=? AND lease_until>?""",
                (timestamp(timedelta(seconds=LEASE_SECONDS)), job["id"], job["lease_token"], timestamp()),
            )
            return change.rowcount == 1

    def finish(self, job, status, *, result=None, error=None):
        with self.db.transaction(write=True) as connection:
            changed = self.execute(
                connection,
                """UPDATE audits SET status=?, result=?, score=?, error=?, finished_at=?, lease_token=NULL,
                   lease_until=NULL WHERE id=? AND status='running' AND lease_token=? AND lease_until>?""",
                (status, json.dumps(result, allow_nan=False) if result is not None else None,
                 result.get("score") if result is not None else None, error, timestamp(),
                 job["id"], job["lease_token"], timestamp()),
            )
            return changed.rowcount == 1
