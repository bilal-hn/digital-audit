# Digital Audit

| Item | State |
| --- | --- |
| Outcome | A web application SM Digital staff can use to audit their own and client websites and export branded reports |
| Mode | Continuous implementation |
| Overall state | `active` |
| Workspace | `/home/bihhlal/Projects/Uni/Digital-Audit` |
| Git branch and starting revision | `main`. Initial checkpoint is the root commit |
| Active checkpoint | `.planning/digital-audit/` |
| Next action | Verify the integrated release, record the dashboard demo and run GitHub CI |

## Scope and completion criteria

- [ ] Staff can sign in, add, edit and archive multiple websites, run audits, see run status and history, compare runs and download their PDFs. Client reports carry SM Digital branding. Staff access is scoped to their workspace, including saved data and report downloads.
- [ ] The scanner accepts public HTTP(S) sites and crawls eligible internal pages with published crawl restrictions, explicit budgets and rate limiting. It reports confirmed broken links, missing or broken images and load errors with source URLs and observations.
- [ ] SEO checks cover titles, meta descriptions, duplicate titles/descriptions, H1–H6 structure, missing alt attributes, URL structure, robots.txt and sitemap availability and validity.
- [ ] Performance checks cover response timings, oversized images, avoidable redirects and Lighthouse metrics via PageSpeed Insights where available. Coverage and provider failures are visible.
- [ ] Rule-based findings include severity and evidence. AI explains and prioritizes verified findings, suggests practical remedies and summarizes site health. Scoring and the underlying audit remain usable during provider failures.
- [ ] Downloaded PDFs include the overall health score, SEO, technical and performance findings, critical issues and recommended improvements. Run records retain the policy version and measured coverage.
- [ ] The project has clean source in a GitHub repository, setup and technical documentation, a demo video and recorded verification on at least five distinct publicly accessible sites.

## Architecture

React, TypeScript and Vite serve the staff dashboard. FastAPI owns authentication, website management, audit enqueueing, results and downloads. PostgreSQL stores workspace-scoped websites, immutable audit snapshots, observations and report metadata. A separate Python worker consumes durable PostgreSQL jobs and runs a bounded HTTP crawler, BeautifulSoup analysis and targeted Playwright rendering. The worker also integrates PageSpeed Insights, runs deterministic scoring, requests AI explanations and renders a PDF. Start with Docker Compose and a storage interface backed by local files in development. Deployments with multiple workers use shared artifact storage.

The first integration contract defines website, audit run, observation and finding schemas, stable finding IDs, scope, run states, score policy version and the PDF input snapshot. Workers lease jobs, renew leases and write idempotently. An expired lease becomes retryable. Bounded attempts and concurrency prevent duplicate work and allow workers to scale independently of the API. Initial interface states cover queued, running, complete, partial and failed.

## Implementation phases

### 1. Foundation and first audit flow · implemented, verification in progress

Dependencies: implementation go-ahead. Set up an isolated Git repo, project layout, Docker Compose, FastAPI, React, PostgreSQL, migrations, CI and `.env.example`. Add staff authentication, workspace-scoped websites, durable jobs and audit status in the dashboard. Connect the API and worker through a local smoke fixture.

- [ ] A clean Compose setup migrates the database. A signed-in staff member can add and archive a site and observe a fixture audit move through queued, running and terminal states. History remains readable after archiving.
- [ ] API and worker tests verify workspace isolation, restart and retry behavior, duplicate-job handling and failed-job status.

Verification: `docker compose up --build`, `pytest`, `npm run build`, and a Playwright smoke flow. Risk: API and worker contract drift or stalled jobs. Establish the state transitions and lease tests here.

### 2. Public crawler and technical findings · implemented, verification in progress

Dependencies: phase 1 job API and schemas. Implement breadth-first internal crawling with URL normalization and deduplication, source-page attribution and bounded HTTP and browser activity. Inspect internal links, outgoing links referenced on audited pages and relevant assets. Keep external destinations to bounded link/asset checks, with no external crawl expansion. Classify confirmed `404`/`410`, page or asset failures, access restrictions and transient failures separately. Use targeted Playwright rendering for JS-dependent pages and bounded observation of failed critical resources.

- [ ] Fixture evidence identifies a broken link with its source and target, missing and failed images, and page load errors. Access-denied, throttled and timed-out requests have separate outcomes from confirmed broken links.
- [ ] Fetch policy respects robots.txt, `Retry-After` and per-origin pacing across workers. HTTP and browser traffic enforce public-only egress, including redirects and subresources. Results show crawl limits and incomplete coverage.

Verification: `pytest -m crawler` using controlled routes for loops, redirects, disallowed paths, rate limits, malformed inputs and synthetic network-policy tests. Optional browser rendering runs under the same destination policy. Risk: third-party JS, crawl traps and unsafe egress. Enforce bounds at the transport layer and test both HTTP and browser paths before any live run.

### 3. SEO and performance evidence · implemented

Dependencies: phase 2 observation contracts. Implement rule checks for titles, meta descriptions, duplicates, heading hierarchy, alt attributes, URL patterns, robots.txt and bounded sitemap parsing. Add request timing, image transfer bytes/dimensions when observable, and redirect chain findings. Use a bounded PageSpeed Insights sample of representative permitted pages with explicit device strategy and availability states.

- [x] Local fixtures prove every SEO requirement, including the distinction between a missing `alt` attribute and intentional `alt=""`.
- [x] Performance answers include observed timings and units, threshold-based image findings and evidence for redirects that can be shortened. Crawl timing and Lighthouse lab metrics are attributed to their respective sources.
- [x] Missing provider data, blocked pages and insufficient samples appear as unavailable or partial. Core findings still complete when the provider is unavailable.

Verification: `pytest -m 'seo or performance'` with repeatable fixtures and provider contract tests, followed by a permitted provider smoke run in phase 6. Risks: unstable network observations, misunderstood URL heuristics and API quota. Record timings, thresholds, device, provider and measurement conditions.

### 4. Scoring and AI recommendations · implemented, live provider smoke pending credentials

Dependencies: phase 3 issue registry and metric contracts. Version the severity rubric and scoring policy. Build a recommendation service that consumes normalized, redacted finding records with stable IDs. Use a strict structured response for the explanation, proposed fix, evidence references, ordering and overall assessment. Validate IDs and type constraints and fall back to rule-based explanations when the provider fails or returns unsupported content.

- [x] The same observation snapshot produces the same score and severity under the same policy. Coverage is visible and a wholly unobserved audit has no numeric score.
- [x] Recommendations reference existing findings and preserve the recorded severity, metrics and score. Tests cover invented IDs, unsupported output and prompt-like content from a scanned page.
- [ ] A configured live call produces valid recommendations and evidence references. Timeouts, provider refusal and missing credentials still produce useful results and an explicit fallback status.

Verification: `pytest -m 'scoring or recommendations'`, review sample AI summaries against fixtures and run a live smoke with SM Digital's configured API credentials when available. Risk: hallucinated claims. Use normalized inputs, structured validation and controlled templates for facts and fallback language.

### 5. Results, comparison and PDF · implemented, verification in progress

Dependencies: phase 1 UI shell and phase 3/4 result and score contracts. Build website management, audit history, audit details, progress feedback and two-run comparison. Implement SM Digital report layout and authenticated downloads from the same result snapshot used by the dashboard. Dashboard and PDF can progress independently once the shared result contract is stable.

- [ ] Staff can trace each reported issue to evidence, compare runs using compatible scope/settings and identify new, resolved and recurring issues. When coverage or score policies differ, the UI shows the difference and avoids claiming unsupported improvement or resolution.
- [ ] PDF is downloadable and readable across multiple pages. It contains the six required sections, crawl coverage, audit date, tool unavailable states where relevant and evidence for highlighted issues. Download access follows workspace permissions.

Verification: `npm run build`, `npx playwright test` on desktop and mobile, `pytest -m reports`, extract PDF text and visually check multi-page rendering. Include keyboard and failure/retry paths. Risks: misleading differences between runs and report drift. Bind comparisons to coverage and derive PDF and UI from one immutable snapshot.

### 6. Live validation, documentation and delivery · in progress

Dependencies: phases 1–5. Run conservative audits on five distinct live public sites and rerun at least one site for a real comparison. Use controlled fixtures for exact positive and negative findings. Document setup, service layout, config, permissions, scoring, limits, deployment and operations. Record a short MP4 showing the website list, a live audit or recorded completed run, evidence, AI recommendations, comparison and PDF download. Deliver source and docs to the authorized SM Digital GitHub destination.

- [x] Five distinct domains have real audit IDs, timestamps, allowed sample URLs, checked counts, restrictions, findings or explicit zero findings, and manually checked evidence. Limited or blocked attempts are recorded and replacement sites used where needed to reach five verified runs.
- [ ] Overall tests, CI and clean-machine setup pass. Independent review findings are resolved or recorded with their impact. Smoke-test live AI and PSI when credentials and quota permit, recording their status separately from local fallbacks.
- [ ] The repository contains clean source, migrations, fixture tests and technical documentation. The verified MP4 and sample PDF are available via an agreed delivery location. GitHub owner/visibility and publish access are settled before pushing.

Verification: run full backend and frontend checks plus combined Playwright flows, reconcile against the completion checklist, and replay the demo file. Risks: public site restrictions, credentials and remote publishing access. Use allowed replacement sites, keep fixtures reproducible and finish local deliverables while external dependencies are arranged.

## Model assignments

| Assignment | Planned model and effort | Ownership |
| --- | --- | --- |
| Coordination and architecture | `gpt-6.2-astra` high | Integration contracts, checkpoint files, release criteria and merge decisions |
| Discovery and evidence mapping | `gpt-6-luna` low | Repository and fixture discovery, live validation candidate research and source pointers |
| Backend foundation, crawler, SEO and performance | `gpt-6.2-sol` medium | API, worker, fetch policy, detector modules and backend regression tests |
| Scoring, AI integration and PDF | `gpt-6.2-sol` medium | Evidence contracts, scoring, provider integration, report generation and tests |
| React dashboard | `gpt-6.2-sol` medium | Website management, audit workflows, comparison UI and frontend tests |
| Independent spec and source review | `gpt-6.2-astra` xhigh | Stable diffs, requirements, defensive review, correctness and failure paths |
| Browser and live verification | `gpt-6.2-astra` high | Playwright journeys, report verification and real-site evidence |
| Bounded documentation and evidence packaging | `gpt-6-luna` medium | Setup/runbook drafts, demo outline and validation evidence index |
| In-app recommendations | OpenAI API `gpt-6.2-sol` medium, configurable | Explain verified findings, order actions and summarize site health using Structured Outputs |

These are planned assignments. The main thread handles coordination with the model assigned to the session. The coding agents work on bounded file ownership and stable interfaces. The coordinator integrates shared changes before independent review. Use an available equivalent when a model is unavailable and record any fallback or missing independent review. Code owns the crawl, issue detection, severity, scoring and comparability decisions.
