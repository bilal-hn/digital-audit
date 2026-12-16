# SiteScope dashboard refresh findings

## Reference inspection

The supplied HTML is a self-contained sample-data prototype. Its useful patterns are a home dashboard with severity/activity summaries, a persistent navigation rail, a multi-step onboarding tour, a guided URL submission flow, animated scanner, dedicated comparison and report views.

## Existing application pointers

- frontend/src/main.tsx owns sign-in, website list, site details, audit enqueue/history and workspace shell.
- frontend/src/AuditResult.tsx owns findings, coverage/pages, recommendations, comparisons, score and report action.
- frontend/src/api.ts contains the authenticated API helpers and current client-side types.
- scripts/browser_smoke.py provides a working fixture with queued/running/complete audits, a two-run comparison, report download and archive/restore.
- Existing workspace scope exposes websites and history per selected site. It does not expose a cross-workspace audit listing or server-side aggregate metrics.

## Integration decisions

- Use loaded website records and per-site histories already supported by the API for dashboard summaries. Do not add backend endpoints until the UI requirements cannot be met from this data.
- Keep cross-site navigation to selected existing audit runs. Label destination screens to make the selection clear.
- Preserve the existing website editor and audit comparison/report endpoints.
- Keep tour dismissal in localStorage, separate from user authentication and server records.
- Use one stable route-stage node and retrigger its entrance class on route-key changes; keying that node by audit would unmount `SiteView` and discard loaded history pages.
- Keep the scan's moving bar indeterminate. The reference animation is useful, but the API exposes no numeric crawl progress, so a percentage would misstate the audit state.
- Use transform-based fills and shimmer for smooth progress/loading motion, and disable animations and transitions entirely for reduced-motion users.

## Risks and unresolved details

- Cross-site history loads can add requests in large workspaces. Active-run polling refreshes first pages and retains the existing list; a complete paginated load runs again after the run finishes.
- The dashboard issue count comes from the newest completed audit detail. It remains unavailable when no result can be loaded.
- The first-run guided tour is centered rather than attached to moving controls, so it remains usable at narrow viewport sizes. There is no replay control by user preference.
- Reduced-motion users see a static radar with the same queued/running status text.

## Final review

- Reports and Compare include archived websites and fetch cursor-paginated histories.
- The browser fixture verifies first-run tour dismissal persistence, both responsive widths, scanner states, comparison recovery, PDF download and archive/restore.
- Independent review found polling, issue-count, tour accessibility, mobile layout and stale browser assertion defects; these were corrected and the browser journey passed again.
- The motion pass also received independent review. Route state retention, reliable latest-result issue counts, reduced-motion timing, accessible animated metrics, and scan-state honesty were checked and corrected.
