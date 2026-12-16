# SiteScope dashboard refresh progress

## Completed

- Added a responsive white/blue dashboard with measured website and audit metrics, cross-site recent activity, issue count, and shortcuts to existing websites and audit records.
- Added Dashboard, Websites, New audit, Compare, Reports and Archive navigation. Reports and comparisons use real completed runs, including archived sites and older history pages.
- Added an accessible first-run walkthrough with Back, Next, Skip, “Don’t show again”, persistent dismissal and keyboard focus handling. The replay button was removed per user preference.
- Added queued/running radar scan feedback with explicit status and reduced-motion support.
- Added a motion layer inspired by the reference: route entrances, staggered rows and copy, metric count-ups, SVG score-ring sweeps, progress fills, and shimmer skeletons. Scan feedback uses an indeterminate sweep with no invented percentage.
- Route animation toggles on a stable container so navigating to an older audit does not remount the selected site's paginated history. Animated values keep a stable exact screen-reader value, and reduced-motion mode removes animation and transition delays.
- Preserved the existing sign-in, website editor, audit history, evidence, recommendations, comparison endpoint and PDF report.
- Fixed browser smoke assertions to match the new dashboard and scanner UI. The independent source review findings were addressed.

## Verification

- Frontend production build: passed.
- Browser smoke journey: passed at 1440px and 390px. Covers login, tour dismissal persistence, website creation/edit, queued/running/completed audits, result tabs, comparison, PDF, archive/restore and history pagination.
- Reduced-motion browser check: route animation computes to `none`; normal mode uses the route entrance animation.
- Independent final review: passed after correcting a scan-status type narrowing and stopping an in-progress count-up immediately if reduced motion is enabled.
- Python smoke-script compilation: passed.
- PDF report tests: passed (2 tests, 18 subtests).
- Diff whitespace check: passed.
- Full backend pytest was attempted but stalled at test_audit_history_survives_worker_restart_and_archiving; it was interrupted. No backend files changed. This remains unverified.
- Removed the `money` (`https://www.smp.money/`) and `sm` (`https://sminternconnect.com/`) website rows and their one audit each from `data/digital-audit.sqlite3`. Verified remaining website/audit rows; the pre-delete temporary backup was removed after verification.
- Recommended practice targets verified against current sources: Books to Scrape, Quotes to Scrape, and the `/pages/` section of Scrape This Site.
- Restored the Compare sidebar destination. It opens the completed audit picker, then loads the selected audit's Compare tab and baseline selector.
- Extended the browser journey to verify the nav state and route flow. Production build and Playwright journeys passed at 1440px and 390px; Python smoke compilation and diff check passed.

## Checkpoint

- Branch: main, starting revision 034e9d2.
- Frontend changes, including the restored Compare menu, are committed and pushed to `origin/main` per user request. The SQLite cleanup is local data and is not part of the commit.
