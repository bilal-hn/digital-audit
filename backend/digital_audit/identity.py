"""Staff authentication and opaque, revocable session cookies."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4


COOKIE = "digital_audit_session"
SESSION_HOURS = 12
PASSWORD_ROUNDS = 600_000


def timestamp(offset=timedelta()):
    return (datetime.now(UTC) + offset).isoformat(timespec="microseconds")


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PASSWORD_ROUNDS)
    return f"{salt}:{key.hex()}"


def bootstrap(database, email, password):
    if email is None and password is None:
        return
    if email is None or password is None or "@" not in email or not 12 <= len(password) <= 512:
        raise ValueError("Set a valid AUDIT_ADMIN_EMAIL and a password of 12–512 characters.")
    email = email.strip().lower()
    execute = database.execute
    with database.transaction(write=True) as connection:
        execute(connection, "INSERT INTO workspaces VALUES (?, ?) ON CONFLICT DO NOTHING", ("sm-digital", "SM Digital"))
        existing = execute(connection, "SELECT id FROM staff WHERE email = ?", (email,)).fetchone()
        if not existing:
            execute(
                connection, "INSERT INTO staff VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (str(uuid4()), "sm-digital", email, password_hash(password)),
            )


def sign_in(database, email, password):
    execute = database.execute
    with database.transaction() as connection:
        staff = execute(
            connection,
            "SELECT s.*, w.name AS workspace FROM staff s JOIN workspaces w ON w.id = s.workspace_id WHERE s.email = ?",
            (email.strip().lower(),),
        ).fetchone()
    stored_hash = staff["password_hash"] if staff else "1" * 32 + ":" + "0" * 64
    valid = hmac.compare_digest(stored_hash, password_hash(password, stored_hash.split(":")[0]))
    if not valid or staff is None:
        return None
    token = secrets.token_urlsafe(32)
    with database.transaction(write=True) as connection:
        execute(connection, "DELETE FROM sessions WHERE expires_at <= ?", (timestamp(),))
        execute(
            connection, "INSERT INTO sessions VALUES (?, ?, ?)",
            (digest(token), staff["id"], timestamp(timedelta(hours=SESSION_HOURS))),
        )
    return token, dict(staff)


def get_identity(database, token):
    if not token or len(token) != 43:
        return None
    with database.transaction() as connection:
        row = database.execute(
            connection,
            """SELECT s.id, s.email, s.workspace_id, w.name AS workspace
               FROM sessions t JOIN staff s ON s.id=t.staff_id JOIN workspaces w ON w.id=s.workspace_id
               WHERE t.token_hash=? AND t.expires_at>?""",
            (digest(token), timestamp()),
        ).fetchone()
    return dict(row) if row else None


def revoke(database, token):
    if token:
        with database.transaction(write=True) as connection:
            database.execute(connection, "DELETE FROM sessions WHERE token_hash=?", (digest(token),))


def admit_login(database, client):
    """Share a short-window limit across API processes without storing raw IPs."""
    period = int(datetime.now(UTC).timestamp()) // 300
    execute = database.execute
    with database.transaction(write=True) as connection:
        execute(connection, "DELETE FROM login_limits WHERE period<?", (period - 1,))
        row = execute(
            connection,
            """INSERT INTO login_limits VALUES (?, ?, 1) ON CONFLICT (client_key, period)
               DO UPDATE SET attempts=login_limits.attempts+1 RETURNING attempts""",
            (digest(client), period),
        ).fetchone()
    return row["attempts"] <= 12
