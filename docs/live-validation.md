# Public-site validation

The updated product demo uses five public scraping-practice sites. These are measured worker runs from 16 December 2026 UTC, using the crawler's normal robots checks, pacing, and five-page cap. All sample audits are partial by design; a capped crawl is not a claim that a site was fully audited. Each sample belongs to the isolated demo dataset, not the regular local database.

| Site | Audit ID | Pages checked | Findings | Score | Status |
| --- | --- | ---: | ---: | ---: | --- |
| [Books to Scrape](https://books.toscrape.com/) | `a5ece80c-1970-4bdd-bda2-37562790e611` | 5 | 18 | 79 | Partial |
| [Quotes to Scrape](https://quotes.toscrape.com/) | `ce43f68f-f547-475f-ac59-e4a813c9bfd7` | 4 | 12 | 80 | Partial |
| [Scrape This Site](https://www.scrapethissite.com/pages/) | `115607aa-a2a3-4892-b784-d721aab20947` | 3 | 10 | 80 | Partial |
| [TestingURL.dev](https://testingurl.dev/) | `c01ca923-bc03-4f5a-b116-14a9cb05ef8f` | 5 | 10 | 78 | Partial |
| [Scraping Sandbox](https://scrapingsandbox.com/) | `9d4ede0b-601d-4e30-ae2c-fb2ec3131e80` | 5 | 1 | 99 | Partial |

The [walkthrough video](digital-audit-demo.mp4) also starts a fresh five-page-capped audit of Scraping Sandbox through the browser. The [sample PDF](sample-report.pdf) is generated from the first Books to Scrape sample above. The recording shows audit history and comparison. Since repeated crawls found different pages under the same small time/page budgets, the comparison explains that differences in measured coverage limit the comparison; it should not be read as a like-for-like score trend.

The measured results can change when websites change. Respect each site's current robots policy and terms, keep request rates low, and use these sites for practice rather than treating the sample scores as authoritative production assessments. For the UI walkthrough, see [demo guide](demo-guide.md).
