from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from digital_audit.api import create_app
from digital_audit.config import Settings
from digital_audit.database import Database
from digital_audit.identity import password_hash
from digital_audit.repository import Repository
from digital_audit.worker import process_one


@pytest.fixture
def configured(tmp_path):
    return Settings(f"sqlite:///{tmp_path / 'audit.sqlite3'}", "staff@example.com", "dummy-test-password")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(configured):
    app = create_app(configured)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            yield client


async def add_website(client, url="https://example.org"):
    response = await client.post("/api/websites", json={"name": "Example", "url": url})
    assert response.status_code == 201, response.text
    return response.json()


async def sign_in(client, email="staff@example.com", password="dummy-test-password"):
    response = await client.post("/api/session", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]


@pytest.mark.anyio
async def test_audit_history_survives_worker_restart_and_archiving(configured, client):
    database = Database(configured.database_url)
    assert (await client.get("/api/websites")).status_code == 401
    await sign_in(client)
    site = await add_website(client)
    site_path = f"/api/websites/{site['id']}"
    queued = await client.post(f"{site_path}/audits")
    assert queued.status_code == 202 and queued.json()["status"] == "queued"
    assert (await client.post(f"{site_path}/audits")).status_code == 409
    assert process_one(Repository(Database(configured.database_url)), lambda job: {
        "score": 80, "findings": [], "coverage": {"checked": 1, "partial": False},
    })
    run_path = f"/api/audits/{queued.json()['id']}"
    result = (await client.get(run_path)).json()
    assert result["status"] == "complete" and result["score"] == 80
    assert (await client.patch(site_path, json={"archived": True})).json()["archived"]
    assert (await client.post(f"{site_path}/audits")).status_code == 409
    assert (await client.get(f"{site_path}/audits")).json()[0]["status"] == "complete"
    assert (await client.delete("/api/session")).status_code == 204
    assert (await client.get(run_path)).status_code == 401
    assert Repository(database).claim() is None


@pytest.mark.anyio
async def test_workspace_isolation(configured, client):
    database = Database(configured.database_url)
    await sign_in(client)
    website = await add_website(client)
    site_url = f"/api/websites/{website['id']}"
    audit_id = (await client.post(f"{site_url}/audits")).json()["id"]
    with database.transaction(write=True) as connection:
        database.execute(connection, "INSERT INTO workspaces VALUES (?, ?)", ("other", "Other Workspace"))
        database.execute(connection, "INSERT INTO staff VALUES (?, ?, ?, ?)",
                         (str(uuid4()), "other", "other@example.com", password_hash("other-test-password")))
    await sign_in(client, "other@example.com", "other-test-password")
    assert (await client.get("/api/websites")).json() == []
    assert (await client.get(f"{site_url}/audits")).status_code == 404
    assert (await client.patch(site_url, json={"archived": True})).status_code == 404
    assert (await client.get(f"/api/audits/{audit_id}")).status_code == 404
    assert (await client.get(f"/api/audits/{audit_id}/report.pdf")).status_code == 404


@pytest.mark.anyio
async def test_expired_worker_cannot_finish_superseded_audit(configured, client):
    database = Database(configured.database_url)
    repository = Repository(database)
    await sign_in(client)
    website = await add_website(client)
    run = (await client.post(f"/api/websites/{website['id']}/audits")).json()
    stale = repository.claim()
    assert stale["attempts"] == 1
    with database.transaction(write=True) as connection:
        database.execute(connection, "UPDATE audits SET lease_until=? WHERE id=?",
                         ("2000-01-01T00:00:00+00:00", run["id"]))
    retry = repository.claim()
    assert retry["attempts"] == 2
    assert not repository.renew(stale)
    assert not repository.finish(stale, "complete", result={"score": 100})
    assert repository.finish(retry, "failed", error="Expected failure from test.")
    assert (await client.get(f"/api/audits/{run['id']}")).json()["status"] == "failed"


@pytest.mark.anyio
async def test_failed_job_and_url_validation(configured, client):
    def fail(_job):
        raise ValueError("test failure")

    await sign_in(client)
    assert (await client.post("/api/websites", json={"url": "http://127.0.0.1/"})).status_code == 422
    assert (await client.post("/api/websites", json={"url": "https://staff@public.example.org/"})).status_code == 422
    assert (await client.post("/api/websites", json={"url": "https://example.org"}, headers={
        "Origin": "https://elsewhere.example.org",
    })).status_code == 403
    website = await add_website(client)
    assert (await client.post("/api/websites", json={"url": "https://EXAMPLE.ORG:443"})).status_code == 409
    audit_id = (await client.post(f"/api/websites/{website['id']}/audits")).json()["id"]
    assert process_one(Repository(Database(configured.database_url)), fail)
    assert (await client.get(f"/api/audits/{audit_id}")).json()["status"] == "failed"


@pytest.mark.anyio
async def test_history_cursor_is_scoped_and_keeps_older_runs(configured, client):
    from digital_audit.repository import HISTORY_PAGE_SIZE

    await sign_in(client)
    site = await add_website(client)
    other = await add_website(client, "https://other.example.org/")
    repository = Repository(Database(configured.database_url))
    for _ in range(HISTORY_PAGE_SIZE + 1):
        repository.enqueue("sm-digital", site["id"], 5)
        job = repository.claim()
        assert repository.finish(job, "complete", result={"score": 80})
    history = f"/api/websites/{site['id']}/audits"
    first = (await client.get(history)).raise_for_status().json()
    assert len(first) == HISTORY_PAGE_SIZE
    assert first[0]["has_result"] and "result" not in first[0]
    older = (await client.get(history, params={"before": first[-1]["id"]})).raise_for_status().json()
    assert len(older) == 1 and older[0]["id"] not in {item["id"] for item in first}
    other_history = f"/api/websites/{other['id']}/audits"
    assert (await client.get(other_history, params={"before": first[-1]["id"]})).status_code == 404
