# Digital Audit demo and sample report

The current [MP4 walkthrough](digital-audit-demo.mp4) is a captioned, desktop recording of the product using five public scraping-practice sandboxes. The [sample PDF](sample-report.pdf) is generated from the measured Books to Scrape audit shown in the demo. Each video audit is capped at five pages; the results are real but intentionally partial.

## Practice sites used

| Site | Start URL | Observed sample | Notes |
| --- | --- | --- | --- |
| Books to Scrape | <https://books.toscrape.com/> | 5 pages; score 79 | The homepage says “We love being scraped”; its catalog is demo data. |
| Quotes to Scrape | <https://quotes.toscrape.com/> | 4 pages; score 80 | Pagination practice site used in Zyte's scraping tutorials. |
| Scrape This Site | <https://www.scrapethissite.com/pages/> | 3 pages; score 80 | Public sandbox for tables, pagination, forms and JavaScript examples. Six discovered URLs were excluded by its crawl policy. |
| TestingURL.dev | <https://testingurl.dev/> | 5 pages; score 78 | Its page says the site is for scraping practice and that robots.txt allows its pages. |
| Scraping Sandbox | <https://scrapingsandbox.com/> | 5 pages; score 99 | The site explicitly invites scraping practice; the crawler excluded disallowed paths. |

The measured runs were collected on 16 December 2026 UTC (17 December in Pakistan) with `--max-pages 5`. All five finished as partial audits because the small page cap, time/request limits, or the sites' crawl rules prevented a complete-site crawl. Books to Scrape was audited more than once so the video can show audit history and a real comparison. The PDF uses the original five-page Books to Scrape result (score 79). When copied into the temporary recording workspace, it receives a new local audit ID and recording-time timestamp; its measured result is unchanged. Scores and coverage are observations from that capture, not promises about a later run.

## What the video demonstrates

- Staff sign-in and the first-run walkthrough, including “Don’t show again”.
- Dashboard metrics, recent activity and the five-site workspace.
- Website search, add and edit dialogs, archive and restore.
- The New audit route, a real crawl, progress state and the completed result.
- Health score, category meters, findings with source evidence, crawled pages, crawl limitations and recommendations.
- The Compare menu, audit selection, baseline selection and comparison results.
- Reports, the downloaded PDF, then sign-out.

The demo has chapter captions but no voice narration. It uses a temporary SQLite database and a throwaway account; it does not read or change your normal local database. The optional OpenAI and PageSpeed integrations are not configured in this recording, so the relevant screens show their normal rule-based or unavailable states.

## Recreate the live video and PDF

This takes live network access and a Chromium installation. The crawler honors each site's robots.txt and uses one request per second; do not raise the page cap just to make the demo look more complete. `live_validation.py` writes temporary audit JSON/PDF inputs and exits successfully when all five hosts return measured HTML.

```bash
npm --prefix frontend run build
PYTHONPATH=backend .venv/bin/python scripts/live_validation.py \
  https://books.toscrape.com/ \
  https://quotes.toscrape.com/ \
  https://www.scrapethissite.com/pages/ \
  https://testingurl.dev/ \
  https://scrapingsandbox.com/ \
  https://books.toscrape.com/ \
  --max-pages 5 --output /tmp/digital-audit-demo-input
PYTHONPATH=backend .venv/bin/python scripts/capture_public_demo.py \
  --results-dir /tmp/digital-audit-demo-input \
  --video docs/digital-audit-demo.mp4 \
  --report docs/sample-report.pdf
```

The recording script imports the four initial sites and the measured Books to Scrape history into a temporary workspace, then adds Scraping Sandbox through the UI and launches a fresh crawl from the browser. It records a new MP4 and saves a PDF through the report button. The isolated workspace and temporary account are discarded when recording finishes.

If a site changes its rules or returns no measurable HTML, leave that result out of the demo and replace it only with another site that explicitly offers a scraping sandbox. Never bypass a block or robots directive. Recheck this guide's observed counts after regenerating the assets.

## Site references

- [Books to Scrape](https://books.toscrape.com/) identifies itself as a scrape-practice sandbox.
- [Zyte's JavaScript tutorial](https://docs.zyte.com/web-scraping/tutorials/main/js.html) uses Quotes to Scrape as a practice target.
- [Scrape This Site](https://www.scrapethissite.com/pages/) describes its public scraping sandbox.
- [TestingURL.dev](https://testingurl.dev/) says it is a scraping test site and that its robots.txt allows its pages.
- [Scraping Sandbox](https://scrapingsandbox.com/) explicitly permits practice crawling and browser automation.
