# Decisions and risks

## Product and engineering decisions

- Project name is **Digital Audit**, with repository slug `digital-audit`. The name works in staff navigation and as the title on client reports. The application lives in its own project folder.
- Initial users are authenticated SM Digital staff who manage multiple client domains and share saved PDFs. Keep persistence and access workspace-scoped from the first migration. Release hosting and external client accounts are open product decisions.
- PostgreSQL provides durable queue and application storage for the initial release. Keep crawler execution outside the web process. Scale workers separately, constrain total/session work and enforce per-origin limits across concurrent jobs. Record run status, duration, coverage, retries and provider availability to support operations.
- Begin with up to 25 internal pages per normal audit, depth 3 and at most one in-flight fetch per origin with an initial one-second interval between request starts. Apply any stricter published policy, honor `Retry-After` and cap total time, redirects, requests and downloaded bytes. Use a more conservative five-page cap for external validation. Tune defaults after fixtures and inspection of documented site rules.
- Respect robots rules for the named audit user agent, including browser subresources where applicable. Use isolated browser contexts, read-only requests, and no form submission or interactions. Apply public-only address checks to navigation, HTTP requests, redirect hops and subresources. Enforce network isolation at egress to keep the fetch policy robust across HTTP and Chromium. Use local fixture infrastructure for defensive validation.
- Evidence includes source URL, destination or element when applicable, observed status or measurement, timestamp, detector ID and severity. Sanitize stored/displayed values and redact sensitive URL parameters before telemetry and AI calls. Store bounded snippets only where evidence requires them. Treat remote HTML, URLs and metadata as untrusted. Render PDFs from controlled, escaped template data and local assets, with network access disabled.
- Initial scoring proposal is 40% technical, 35% SEO and 25% performance. Within each category, apply versioned severity penalties to measured opportunities, with caps and deterministic aggregation. Document the exact formula and thresholds for version 1 and test them before release. Surface unavailable optional measurements and audited coverage. Clearly label incomplete runs and show comparable score deltas only for compatible runs. Mark a finding resolved only if the same target and rule were checked successfully in the later run.
- Google PageSpeed Insights is the first Lighthouse integration. Run it on a limited, configurable sample of permitted public pages, with a fixed mobile baseline for comparisons. Save strategy, timing, available metrics and provider statuses. The crawler's own performance tests can run independently. [Google PageSpeed Insights API](https://developers.google.com/speed/docs/insights/v5/reference/pagespeedapi/runpagespeed)
- Use `gpt-6.2-sol` via the OpenAI Responses API for grounded recommendations. Send scoped evidence records and canonical rule guidance as data. Give the model no tools or raw HTML. Keep confirmed facts and severity in structured fields and render those directly from persisted observations. Fall back to templates for invalid references or unavailable provider output. [GPT-6.2 Sol model](https://developers.openai.com/api/docs/models/gpt-6.2-sol)
- Generate PDFs from a shared report snapshot using a Jinja HTML template and Playwright Chromium. Start with an SM Digital wordmark, neutral styling and portable local fonts. Use provided brand assets if available during implementation. Use the same snapshot for dashboard summaries and report data.

## Live website validation

Proposed candidates to vet in phase 6 are `www.iana.org`, `www.python.org`, `www.djangoproject.com`, `www.sqlite.org` and `fastapi.tiangolo.com`. Reserve candidates are `www.w3.org` and `docs.github.com`. These are candidates only. Check current robots files and published limits before running. Use permitted paths and permitted hours where stated. Skip restricted or unstable targets, record the reason and validate a replacement. Include a public SM Digital site if its URL is available and access policy permits it.

In each run, log audit ID, scope, response categories, timings, evidence URLs, number checked and skip/restriction reasons. Spot-check reported observations. A site without detected problems is a valid measured run. Use dedicated fixtures for deliberately seeded errors such as missing titles or images, redirects and duplicates. Keep evidence and provider outputs sanitized when packaging the repository and demo.

## Open items for later phases

- The verified public repository destination is `bilal-hn/digital-audit`. Use configured user authorship for local checkpoints.
- Availability of SM Digital branding and a live SM Digital site URL. Use textual branding and other eligible public validation sites where needed.
- API access for live OpenAI recommendations and Google PSI quota. Local checks and fallback behavior remain independently testable.
- Deployment destination, if a hosted instance is subsequently requested. The required deliverables include a runnable local application and demo, so hosting does not block the build.

## Resumed implementation decisions

- The implemented stack uses a bounded standard-library HTML parser and an offline PDF writer. Chromium replay is optional on a Linux worker with user, network and PID namespace support. The default Compose build audits origin HTML. Rendering with unmet network dependencies reports partial coverage.
- Model output assembles cited facts and selects approved actions from bounded inputs. The crawler owns measurements, severity and scores. Invalid provider outputs fall back to deterministic guidance.
- Live verification uses queued single-page worker runs. See `docs/live-validation.md` for the audit IDs, discarded attempts, independent spot checks and repeat comparison.

## Checkpoint trigger findings

The current session does not expose a remaining-quota trigger to the assistant. Exact 10%-remaining account-quota checkpointing would require a client integration that receives Codex App Server rate-limit updates and writes a snapshot, such as when `usedPercent` reaches 90 for the configured quota window. That integration is outside this setup. [Codex App Server](https://learn.chatgpt.com/docs/app-server)

Context capacity is distinct from account quota. A trusted `PreCompact` hook can run when Codex is about to compact the chat. Its event marks compaction and does not expose an exact 10%-remaining threshold. No hook is configured for this project. [Codex hooks](https://learn.chatgpt.com/docs/hooks#precompact)
