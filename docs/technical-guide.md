# Technical guide

## Services and data flow

React and Vite build the staff dashboard. FastAPI serves the dashboard and workspace-scoped API. The API writes jobs to PostgreSQL and returns immediately. The worker claims jobs with an atomic lease, renews leases while processing, and can reclaim jobs from interrupted workers. Stale workers cannot overwrite a result after another worker claims their job. SQLite supports local development and fixture tests. Use PostgreSQL for workers that run on separate machines.

The crawler supplies observed source URLs, findings, check opportunities, timings and coverage. The results service assigns stable finding IDs, calculates scores, generates recommendations and saves the result snapshot with the audit. The dashboard and PDF use the same snapshot. Reports are generated on demand and released only through a workspace-authorized endpoint.

## Accounts and configuration

- `AUDIT_ADMIN_EMAIL` and `AUDIT_ADMIN_PASSWORD` provision an initial staff account. An existing email retains its stored password when the service restarts.
- Staff sign in with a server-side session carried by a revocable, HTTP-only cookie. Set `AUDIT_SECURE_COOKIE=true` behind an HTTPS reverse proxy.
- `AUDIT_DATABASE_URL` accepts `postgresql://` and `sqlite:///` URLs. The API and worker apply versioned migrations before handling traffic.
- `AUDIT_MAX_PAGES` caps page attempts per audit from 1 to 25. The worker applies additional request, time, depth and downloaded-byte limits.
- Keep provider keys outside version control. Configure `OPENAI_MODEL` only with a model supporting the required structured response schema.
- Keep the API and worker on a private service network. Publish the staff UI behind TLS and use an outbound firewall that limits the worker's access to public destinations and the required database service.

## Crawl behavior

The crawler uses bounded read-only HTTP requests, validates public destinations before connection and again on redirects, honors robots.txt and `Retry-After`, and limits request rates across origins. Internal crawl expansion is limited to the starting hostname and its corresponding bare or `www` form. Outgoing links and referenced assets may receive bounded checks. Protected, throttled and unmeasured resources are reported separately from confirmed broken links.

The default worker analyzes origin HTML. On a Linux host with Playwright Chromium and unprivileged user, network and PID namespaces, install Playwright and start the worker with `AUDIT_RENDER=true` for targeted rendering. The worker can replay up to two suspected JavaScript shells per run, using the audited HTML and up to six robots-permitted first-party scripts per shell. Chromium runs inside an isolated network and PID namespace and receives no provider or database credentials. The worker keeps the HTML crawl and independently checks references observed in the browser snapshot. Pages that depend on additional network requests, fail to render, or change their address report partial or unavailable coverage. Run the rendering worker under a service-level memory and process limit. The default Compose worker uses the origin HTML path.

Technical checks use response and redirect observations, image references and reported resource failures. SEO rules use the fetched document and sitemap data. Load times are observed request-to-response-header timings from the audit worker. Lighthouse lab data is a separately reported optional mobile sample. Content length and image dimensions are checked when observable within the download budget.

Scoring policy v1 deducts 30, 15, 7 or 3 points for each unique critical, high, medium or low finding in its category. The category penalty is scaled by five divided by the larger of five or that category’s distinct measured URL count. Each category score is bounded at zero, and the overall score weights technical at 40%, SEO at 35% and performance at 25%, normalized across available categories. OpenAI uses cited, verified evidence to assemble the assessment, explain findings and prioritize approved repairs. Missing or invalid AI output falls back to rule guidance. An audit with no measured page has no health score. Comparisons calculate a score delta only when scope, detector version, measurement source, coverage and check opportunities support the comparison. A finding is resolved when the later audit passes the matching check. Otherwise its resolution remains unverified. A newly observed issue without a comparable baseline is reported separately from a verified new issue. PDF display currently uses Helvetica and may substitute visible glyphs outside WinAnsi while keeping original text available for extraction.

## Live validation

Review the target sites' current usage and crawling restrictions before running. Use public paths that permit crawling and replace blocked targets with reviewed alternatives. This script creates real queued audit records in an isolated workspace and processes them through the production worker. It saves evidence and PDFs per domain. Repeat a URL within the same invocation to save a comparison. A result without measured HTML does not count toward the required five.

```bash
PYTHONPATH=backend python scripts/live_validation.py \
  https://www.iana.org/ https://www.python.org/ https://www.djangoproject.com/ \
  https://www.sqlite.org/ https://fastapi.tiangolo.com/
```

For acceptance, inspect five recorded audits, confirm evidence against sample source pages, and repeat one audit to check comparison. Document observed limitations, such as a restriction, a reduced crawl budget, an unavailable Lighthouse sample or missing AI credentials. Run the Playwright browser flow in an environment with Chromium and loopback networking.

## Browser verification and recording

Build the frontend first. The Playwright journey starts an isolated API with a temporary database and processes a controlled site fixture through the real crawler and worker. It covers sign-in failure and success, website creation, two audits, PDF download, comparison and archiving at desktop and mobile widths.

```bash
pip install 'playwright>=1.60,<2'
python -m playwright install chromium
npm --prefix frontend run build
PYTHONPATH=backend python scripts/browser_smoke.py --record
```

Screenshots, downloaded PDFs and recorded WebM files appear under `artifacts/browser/`. The committed MP4 is a captioned end-to-end product tour using live audit snapshots from five designated scraping-practice sites. Its sample PDF is a real Books to Scrape audit with a small page budget. See [demo-guide.md](demo-guide.md) for the tested coverage, feature list and commands to reproduce both assets. Use `PYTHONPATH=backend python scripts/capture_demo.py` to reproduce the separate deterministic API fixture and PDF without Chromium.

On a supported Linux host, set `DIGITAL_AUDIT_TEST_RENDER=1` when running the backend tests to exercise Chromium's replay, blocked-dependency and navigation behavior in the isolated namespaces.
