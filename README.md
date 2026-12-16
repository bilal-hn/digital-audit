# Digital Audit

Digital Audit helps SM Digital staff manage website audits and share evidence-backed reports. Staff can save sites, run audits, review affected pages and prioritize fixes, compare results over time, and download PDF reports.

## Run with Docker Compose

Use Docker with the Compose plugin. Copy the sample environment file and set a staff email and a password of at least 12 characters. Set `POSTGRES_PASSWORD` to a long random hexadecimal value so it can be used in the database URL as written.

```bash
cp .env.example .env
openssl rand -hex 24
docker compose up --build
```

Open http://localhost:8000 and sign in. Add a public website URL, select **Run audit**, and open the saved results when the worker finishes. Run a second audit on the same website to open the **Compare** tab. Select **Download PDF** to save the client report.

### Optional API integrations

The crawler discovers findings and calculates scores with the project's built-in checks. OpenAI is optional: when configured, it can organize the evidence-backed assessment and prioritize the repair recommendations. It does not crawl pages or invent findings. Without a key, the app generates the assessment and recommendations with its built-in rules. Reports display the saved audit result, so adding a key does not retroactively change earlier reports; run a new audit to use it.

For Docker Compose, set these values in `.env` before starting the worker:

```dotenv
OPENAI_API_KEY=your-provider-key
OPENAI_MODEL=gpt-6.2-sol
```

Then start or recreate the worker so it receives the settings:

```bash
docker compose up -d --force-recreate worker
```

`OPENAI_MODEL` is optional; the default is `gpt-6.2-sol`. Keep the key in `.env` or a secret manager, and never put it in frontend code or commit it. For local development, set `OPENAI_API_KEY` in the same terminal where you start `digital_audit.worker` (in Fish, use `set -x OPENAI_API_KEY 'your-provider-key'`; in Bash, use `export OPENAI_API_KEY='your-provider-key'`).

`PAGESPEED_API_KEY` is a separate optional integration for mobile Lighthouse data from Google PageSpeed Insights. If a provider is unavailable, the app reports that status and continues with its rule-based recommendations.

## Local development

Use Python 3.12+ and Node.js 24. When using SQLite for development, start the API and worker from the same working directory with the same `AUDIT_DATABASE_URL`. PostgreSQL is the Compose default.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
```

Set `AUDIT_ADMIN_EMAIL` and `AUDIT_ADMIN_PASSWORD` in your shell. Start the API and worker in separate terminals.

```bash
PYTHONPATH=backend uvicorn digital_audit.api:app
PYTHONPATH=backend python -m digital_audit.worker
```

For frontend development, run `npm --prefix frontend run dev` with the API running on port 8000 and open the URL printed by Vite.

## Demo

[Watch the updated product walkthrough](docs/digital-audit-demo.mp4) and [download the current sample report](docs/sample-report.pdf). The captioned walkthrough uses five scraping-practice websites and covers the workspace tour, dashboard, website management, live audit flow, evidence, recommendations, comparison, reports, and archive/restore. The PDF is generated from a measured Books to Scrape audit. Crawl budgets are deliberately small, so the recorded audits are partial samples; see the [demo guide](docs/demo-guide.md) for exact coverage and reproduction steps.

## Verify

```bash
PYTHONPATH=backend python -m pytest backend/tests
npm --prefix frontend run build
```

See the [technical guide](docs/technical-guide.md) for run states, crawler scope, score behavior and production setup. The [public-site validation record](docs/live-validation.md) lists audit IDs, coverage and spot checks.
