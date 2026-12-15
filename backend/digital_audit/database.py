"""Small SQL persistence layer with PostgreSQL and local SQLite support."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path


MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS workspaces (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS staff (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL REFERENCES workspaces(id),
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        staff_id TEXT NOT NULL REFERENCES staff(id),
        expires_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS websites (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL REFERENCES workspaces(id),
        name TEXT NOT NULL,
        url TEXT NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        UNIQUE (workspace_id, url)
    );
    CREATE TABLE IF NOT EXISTS audits (
        id TEXT PRIMARY KEY,
        website_id TEXT NOT NULL REFERENCES websites(id),
        url TEXT NOT NULL,
        website_name TEXT NOT NULL,
        page_limit INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'complete', 'partial', 'failed')),
        created_at TEXT NOT NULL,
        finished_at TEXT,
        score INTEGER,
        result TEXT,
        error TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        lease_token TEXT,
        lease_until TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS audit_one_active
        ON audits (website_id) WHERE status IN ('queued', 'running');
    CREATE INDEX IF NOT EXISTS audit_schedule ON audits (status, created_at);
    CREATE INDEX IF NOT EXISTS audit_history ON audits (website_id, created_at);
    CREATE INDEX IF NOT EXISTS session_expiry ON sessions (expires_at);
    """,
    """
    CREATE TABLE IF NOT EXISTS login_limits (
        client_key TEXT NOT NULL,
        period INTEGER NOT NULL,
        attempts INTEGER NOT NULL,
        PRIMARY KEY (client_key, period)
    );
    CREATE INDEX IF NOT EXISTS login_limits_period ON login_limits (period);
    """,
    """
    CREATE TABLE IF NOT EXISTS origin_pacing (
        origin TEXT PRIMARY KEY,
        next_request DOUBLE PRECISION NOT NULL
    );
    """,
    """
    ALTER TABLE origin_pacing ADD COLUMN last_started DOUBLE PRECISION NOT NULL DEFAULT 0;
    ALTER TABLE origin_pacing ADD COLUMN retry_until DOUBLE PRECISION NOT NULL DEFAULT 0;
    """,
)


class Database:
    def __init__(self, url: str):
        self.postgres = url.startswith(("postgresql://", "postgres://"))
        if not self.postgres:
            if not url.startswith("sqlite:///"):
                raise ValueError("Use a PostgreSQL or SQLite database URL.")
            self.path = Path(url.removeprefix("sqlite:///"))
        self.url = url

    def connect(self):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row

            return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def transaction(self, *, write=False):
        connection = self.connect()
        try:
            if write and not self.postgres:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def execute(self, connection, sql, parameters=()):
        if self.postgres:
            sql = sql.replace("?", "%s")
        return connection.execute(sql, parameters)

    def migrate(self):
        if not self.postgres:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction(write=True) as connection:
            if self.postgres:
                connection.execute("SELECT pg_advisory_xact_lock(431426018)")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)"
            )
            applied = {row["version"] for row in connection.execute("SELECT version FROM schema_migrations")}
            for version, migration in enumerate(MIGRATIONS, start=1):
                if version in applied:
                    continue
                for statement in migration.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                self.execute(connection, "INSERT INTO schema_migrations VALUES (?)", (version,))
