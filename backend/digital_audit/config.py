"""Runtime configuration shared by the API and worker."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_email: str | None = None
    admin_password: str | None = None
    secure_cookie: bool = False
    max_pages: int = 25

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            database_url=os.getenv("AUDIT_DATABASE_URL", "sqlite:///data/digital-audit.sqlite3"),
            admin_email=os.getenv("AUDIT_ADMIN_EMAIL"),
            admin_password=os.getenv("AUDIT_ADMIN_PASSWORD"),
            secure_cookie=os.getenv("AUDIT_SECURE_COOKIE", "false").lower() == "true",
            max_pages=max(1, min(25, int(os.getenv("AUDIT_MAX_PAGES", "25")))),
        )
