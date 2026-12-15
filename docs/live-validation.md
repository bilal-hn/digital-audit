# Public-site validation

On 2026-12-15 the production worker processed the following one-page audit samples from real queued records in an isolated workspace. The scanner reviewed applicable robots directives before each fetch. Each checked page was independently fetched to spot-check the observations below. Partial runs retain their findings and show the limits of the sample.

| Public page | Audit ID | Started (UTC) | Pages checked | Findings | Status and spot check |
| --- | --- | --- | ---: | ---: | --- |
| [Python.org](https://www.python.org/) | `82e6a08f-2aa4-4555-9d1b-952a76de605e` | 09:12:20 | 1 | 2 | Partial. The homepage source contained five H1 elements. Page, external-reference and time limits, blocked paths, and a timeout reduced coverage. |
| [Django](https://www.djangoproject.com/) | `ff371e17-6fbf-4e54-9b30-7f54b43c926c` | 09:13:55 | 1 | 2 | Partial. The description meta tag had an empty content attribute. Page and external-reference budgets, robots restrictions and transient fetch failures reduced coverage. |
| [Example Domain](https://example.com/) | `16aac634-2483-4bae-a07b-cf25e5619714` | 09:13:21 | 1 | 4 | Complete. The independently fetched source had no description meta tag. |
| [Debian](https://www.debian.org/) | `07bc1546-aaf2-475a-a023-35c77dbe8f32` | 09:13:21 | 1 | 4 | Partial. The homepage source contained four H1 elements. The page limit, robots policy availability and request timeouts reduced coverage. |
| [RFC Editor](https://www.rfc-editor.org/) | `12debd13-87e8-4682-a2bb-70332fa2c442` | 09:13:21 | 1 | 1 | Partial. The homepage source had an H2 before its H1. Page and external-origin limits and a robots restriction reduced coverage. |

The Example Domain repeat, `c10f875a-e7d2-4c4e-8598-8bc8a1c5de5f`, checked the same page. Both audits scored 94 and the comparison reported four recurring findings and a zero-point score change. The dataset also includes unmeasured attempts from IANA and W3C, which encountered DNS and access errors respectively. Earlier scanner-only attempts also measured SQLite. The table counts only completed worker samples with measured HTML.

OpenAI and PageSpeed Insights were unconfigured for these public runs. The reports used the rule-based fallback and record the Lighthouse availability status. The [sample PDF](sample-report.pdf) uses a controlled fixture to demonstrate multiple report sections and pages.
