"""Digital Audit web API and dashboard entry point."""

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .database import Database
from .identity import COOKIE, SESSION_HOURS, admit_login, bootstrap, get_identity, revoke, sign_in
from .repository import ConflictError, Repository


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=512)


def normalize_public_url(value):
    from .crawl_transport import FetchError, normalize_url

    value = value.strip()
    if not value or re.search(r"[\x00-\x20\x7f\\]", value):
        raise ValueError("Enter a valid public HTTP or HTTPS URL.")
    if "://" not in value:
        value = "https://" + value
    try:
        return normalize_url(value)
    except FetchError as exc:
        raise ValueError("Enter a public HTTP or HTTPS URL without credentials or sensitive query parameters.") from exc


class WebsiteInput(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=2048)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Enter a website name.")
        return value

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        return normalize_public_url(value) if value is not None else value


class WebsiteUpdate(WebsiteInput):
    archived: bool | None = None


def required(value, label):
    if value is None:
        raise HTTPException(404, f"{label} not found.")
    return value


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_environment()
    database = Database(settings.database_url)
    repository = Repository(database)

    @asynccontextmanager
    async def lifespan(_app):
        database.migrate()
        bootstrap(database, settings.admin_email, settings.admin_password)
        yield

    app = FastAPI(title="Digital Audit", lifespan=lifespan)

    @app.middleware("http")
    async def request_policy(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
                return JSONResponse({"detail": "Cross-origin changes are not allowed."}, status_code=403)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-origin changes are not allowed."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ConflictError)
    async def conflict(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    def identity(request: Request):
        member = get_identity(database, request.cookies.get(COOKIE))
        if not member:
            raise HTTPException(401, "Sign in to Digital Audit.")
        return member

    @app.get("/api/health")
    def health():
        with database.transaction() as connection:
            connection.execute("SELECT 1")
        return {"status": "ok"}

    @app.post("/api/session")
    def login(body: Login, request: Request, response: Response):
        peer = request.client.host if request.client else "unknown"
        if not admit_login(database, peer):
            raise HTTPException(429, "Too many sign-in attempts. Try again in a few minutes.",
                                headers={"Retry-After": "300"})
        signed = sign_in(database, body.email, body.password)
        if not signed:
            raise HTTPException(401, "The email or password is incorrect.")
        token, member = signed
        revoke(database, request.cookies.get(COOKIE))
        response.set_cookie(
            COOKIE, token, max_age=SESSION_HOURS * 3600, httponly=True,
            secure=settings.secure_cookie, samesite="lax", path="/",
        )
        return {"email": member["email"], "workspace": member["workspace"]}

    @app.get("/api/session")
    def session(member=Depends(identity)):
        return {"email": member["email"], "workspace": member["workspace"]}

    @app.delete("/api/session", status_code=204)
    def logout(request: Request, response: Response):
        revoke(database, request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/", secure=settings.secure_cookie, httponly=True, samesite="lax")

    @app.get("/api/websites")
    def sites(member=Depends(identity)):
        return repository.websites(member["workspace_id"])

    @app.post("/api/websites", status_code=201)
    def add_site(body: WebsiteInput, member=Depends(identity)):
        if body.url is None:
            raise HTTPException(422, "Enter a website URL.")
        return repository.add_website(member["workspace_id"], body.name or urlsplit(body.url).hostname, body.url)

    @app.patch("/api/websites/{site_id}")
    def update_site(site_id: str, body: WebsiteUpdate, member=Depends(identity)):
        changes = body.model_dump(exclude_none=True)
        return required(repository.edit_website(member["workspace_id"], site_id, changes), "Website")

    @app.get("/api/websites/{site_id}/audits")
    def history(site_id: str, before: str | None = None, member=Depends(identity)):
        return required(repository.history(member["workspace_id"], site_id, before), "Website or audit cursor")

    @app.post("/api/websites/{site_id}/audits", status_code=202)
    def start_audit(site_id: str, member=Depends(identity)):
        return required(repository.enqueue(member["workspace_id"], site_id, settings.max_pages), "Website")

    @app.get("/api/audits/{audit_id}")
    def read_audit(audit_id: str, member=Depends(identity)):
        return required(repository.get_audit(member["workspace_id"], audit_id), "Audit")

    @app.get("/api/audits/{audit_id}/compare")
    def compare_audits(audit_id: str, baseline: str, member=Depends(identity)):
        current = required(repository.get_audit(member["workspace_id"], audit_id), "Audit")
        previous = required(repository.get_audit(member["workspace_id"], baseline), "Audit")
        if current["website_id"] != previous["website_id"] or current["id"] == previous["id"]:
            raise HTTPException(422, "Choose two different audits of the same saved website.")
        if current["result"] is None or previous["result"] is None:
            raise HTTPException(409, "Both audits need results before they can be compared.")
        from .results import compare

        return compare(current["result"], previous["result"])

    @app.get("/api/audits/{audit_id}/report.pdf")
    def report(audit_id: str, member=Depends(identity)):
        audit = required(repository.get_audit(member["workspace_id"], audit_id), "Audit")
        if audit["result"] is None:
            raise HTTPException(409, "The report is available after audit results are saved.")
        from .reports import report_pdf

        pdf = report_pdf({"name": audit["website_name"], "url": audit["url"]}, audit)
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="digital-audit-{audit["id"]}.pdf"'})

    static_dir = Path(os.getenv("AUDIT_WEB_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="dashboard")
    return app


app = create_app()
