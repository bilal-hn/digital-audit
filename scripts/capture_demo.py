"""Capture an API, worker and PDF walkthrough with the controlled demo site."""

import argparse
import asyncio
import json
import os
import tempfile
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from demo_fixture import DEMO_EMAIL, DEMO_PASSWORD, SITE_NAME, SITE_URL, demo_result
from digital_audit.api import create_app
from digital_audit.config import Settings
from digital_audit.database import Database
from digital_audit.repository import Repository
from digital_audit.worker import process_one


async def capture(output):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        settings = Settings(f"sqlite:///{directory}/demo.sqlite3", DEMO_EMAIL, DEMO_PASSWORD)
        app = create_app(settings)
        repository = Repository(Database(settings.database_url))
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://demo.local") as client:
                response = await client.post("/api/session", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
                response.raise_for_status()
                response = await client.post("/api/websites", json={"name": SITE_NAME, "url": SITE_URL})
                site = response.raise_for_status().json()
                root = f"/api/websites/{site['id']}/audits"
                runs = []
                for repaired in (False, True):
                    queued = (await client.post(root)).raise_for_status().json()
                    assert queued["status"] == "queued"
                    assert process_one(repository, lambda job: demo_result(job, repaired=repaired))
                    run = (await client.get(f"/api/audits/{queued['id']}")).raise_for_status().json()
                    assert run["result"]["coverage"]["checked"] == 1
                    runs.append(run)
                first, latest = runs
                comparison = (await client.get(
                    f"/api/audits/{latest['id']}/compare", params={"baseline": first["id"]},
                )).raise_for_status().json()
                assert any(item["rule"] == "missing_title" for item in comparison["resolved"])
                draft_pdf = (await client.get(f"/api/audits/{first['id']}/report.pdf")).raise_for_status().content
                assert draft_pdf.startswith(b"%PDF")
                (output / "sample-report.pdf").write_bytes(draft_pdf)
                (output / "demo-results.json").write_text(json.dumps({
                    "runs": runs, "comparison": comparison, "fixture": SITE_URL,
                }, indent=2), encoding="utf-8")
                print(f"Scores {first['score']} → {latest['score']}. {len(comparison['resolved'])} resolved finding(s).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/demo"))
    args = parser.parse_args()
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("PAGESPEED_API_KEY", None)
    asyncio.run(capture(args.output))


if __name__ == "__main__":
    main()
