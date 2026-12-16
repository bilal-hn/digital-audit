import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  api, ApiError, auditPath, displayDate, downloadReport, errorMessage, hasResult, hostname,
  inProgress, newestFirst, websitePath, type Audit, type AuditDetail, type Session, type Website,
} from "./api";
import { AuditResult } from "./AuditResult";
import { DashboardHome } from "./DashboardHome";
import { AuditProgress } from "./AuditProgress";
import { GuidedTour, shouldShowTour } from "./GuidedTour";
import { LoadingSkeleton } from "./Motion";
import { Brand, Empty, ErrorBanner, Icon, Modal, Status } from "./ui";
import "./style.css";

type View = { kind: "dashboard" | "active" | "archived" | "new-audit" | "compare" | "reports" } | { kind: "website" | "audit"; websiteId: string; auditId?: string; resultTab?: string };

function useResource<T>(path: string | null, onUnauthorized?: () => void, repeat?: (data: T) => boolean) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path: "" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load(resource: string) {
      try {
        const data = await api<T>(resource, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ path: resource, data });
        if (repeat?.(data)) timer = setTimeout(() => { void load(resource); }, 2000);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401 && onUnauthorized) {
          onUnauthorized();
          return;
        }
        setState((previous) => ({ path: resource, data: previous.path === resource ? previous.data : undefined, error: errorMessage(error) }));
      }
    }
    void load(path);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, attempt, onUnauthorized, repeat]);
  return {
    data: path === state.path ? state.data : undefined,
    error: path === state.path ? state.error : undefined,
    refresh: () => setAttempt((value) => value + 1),
    update: (transform: (data: T) => T) => setState((previous) => (
      previous.path === path && previous.data !== undefined
        ? { ...previous, data: transform(previous.data) }
        : previous
    )),
  };
}

const pollRuns = (audits: Audit[]) => audits.some(inProgress);
const displayWorkspace = (workspace: string) => workspace && !/^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(workspace) ? workspace : "SM Digital";

function SignIn({ onSignedIn }: { onSignedIn: (session: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api<Session>("/session", {
        method: "POST",
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      }));
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return <main className="login">
    <aside className="login-brand"><Brand />
      <div className="login-presentation">
        <span className="login-icon"><Icon name="activity" size={48} /></span>
        <h1>Website health,<br />in one workspace.</h1>
        <p>Review technical, SEO and performance findings and share branded audit reports.</p>
      </div>
      <span className="login-staff"><i />SM Digital staff workspace</span>
    </aside>
    <section className="login-content" aria-labelledby="login-heading">
      <form className="login-form" onSubmit={submit}>
        <h2 id="login-heading">Sign in</h2>
        <p>Use your SM Digital staff account.</p>
        {error && <ErrorBanner message={error} />}
        <label>Email <input type="email" name="email" autoComplete="email" required /></label>
        <label>Password <input type="password" name="password" autoComplete="current-password" required /></label>
        <button className="button primary" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}<Icon name="arrow" /></button>
      </form>
    </section>
  </main>;
}

function WebsiteEditor({ site, onClose, onSave, onUnauthorized }: {
  site?: Website; onClose: () => void; onSave: (site: Website) => void; onUnauthorized: () => void;
}) {
  const nameInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const name = String(form.get("name")).trim();
    const url = String(form.get("url")).trim();
    if (!name || !/^https?:\/\//i.test(url)) {
      setError("Enter a website name and a URL that starts with https:// or http://.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      onSave(await api<Website>(site ? websitePath(site.id) : "/websites", {
        method: site ? "PATCH" : "POST",
        body: JSON.stringify({ name, url }),
      }));
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  return <Modal title={site ? "Edit website" : "Add website"} close={onClose} initialFocus={nameInput}>
    <form className="modal-form" onSubmit={submit}>
      {error && <ErrorBanner message={error} />}
      <label>Website name <input ref={nameInput} name="name" defaultValue={site?.name} placeholder="Client or project name" required /></label>
      <label>Website URL <input name="url" type="url" defaultValue={site?.url} placeholder="https://example.com" required /></label>
      <div className="modal-actions">
        <button type="button" className="button secondary" onClick={onClose}>Cancel</button>
        <button type="submit" className="button primary" disabled={busy}>{busy ? "Saving…" : site ? "Save changes" : "Add website"}</button>
      </div>
    </form>
  </Modal>;
}

function WebsiteList({ websites, archived, onOpen, onAdd, onNavigate }: {
  websites: Website[];
  archived: boolean;
  onOpen: (site: Website) => void;
  onAdd: () => void;
  onNavigate: (view: View) => void;
}) {
  const [search, setSearch] = useState("");
  const sites = websites.filter((site) => site.archived === archived);
  const visible = sites.filter((site) => `${site.name} ${site.url}`.toLowerCase().includes(search.trim().toLowerCase()));
  return <>
    <div className="page-heading"><div><h1>{archived ? "Archived websites" : "Websites"}</h1>
      <p>{archived ? "Open an archived website to review its audit history or restore it." : "Manage your websites and track their audit history."}</p>
    </div>{!archived && <button className="button primary" onClick={onAdd}><Icon name="plus" />Add website</button>}</div>
    {!archived && <div className="workspace-metrics">
      <div className="workspace-metric"><span className="metric-icon"><Icon name="globe" size={21} /></span><span><small>Active websites</small><strong>{sites.length}</strong></span></div>
      <button className="workspace-metric" type="button" onClick={() => onNavigate({ kind: "archived" })}><span className="metric-icon muted"><Icon name="archive" size={21} /></span><span><small>Archived websites</small><strong>{websites.length - sites.length}</strong></span><Icon name="arrow" /></button>
    </div>}
    <section className="panel sites-panel">
      <div className="section-heading"><div><h2>{archived ? "Archive" : "Website directory"}</h2><p>{sites.length} {sites.length === 1 ? "website" : "websites"}</p></div>
        {sites.length > 0 && <label className="search"><Icon name="search" /><span className="sr-only">Search websites</span><input type="search" placeholder="Search websites" value={search} onChange={(event) => setSearch(event.target.value)} /></label>}
      </div>
      {visible.length ? <div className="table-wrap"><table className="website-table">
        <thead><tr><th scope="col">Website</th><th scope="col">Added</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{visible.map((site) => <tr key={site.id}>
          <td><div className="website-cell"><span className="site-icon"><Icon name="globe" size={20} /></span><div><button type="button" className="text-action" onClick={() => onOpen(site)}>{site.name}</button><small>{hostname(site.url)}</small></div></div></td>
          <td>{displayDate(site.created_at)}</td>
          <td className="row-action"><button type="button" className="icon-button" aria-label={`Open ${site.name}`} onClick={() => onOpen(site)}><Icon name="arrow" /></button></td>
        </tr>)}</tbody>
      </table></div> : <Empty title={search ? "No matching websites" : archived ? "No archived websites" : "Add your first website"} icon={archived ? "archive" : "globe"} />}
    </section>
  </>;
}

function AuditHistory({ audits, onOpen, olderButton }: { audits: Audit[]; onOpen: (id: string) => void; olderButton?: ReactNode }) {
  return <section className="panel">
    <div className="section-heading"><div><h2>Audit history</h2><p>{audits.length} {audits.length === 1 ? "run" : "runs"}</p></div></div>
    {audits.length ? <div className="table-wrap"><table className="audit-table">
      <thead><tr><th scope="col">Started</th><th scope="col">Status</th><th scope="col">Score</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
      <tbody>{audits.map((audit) => <tr key={audit.id}>
        <td><button type="button" className="text-action" onClick={() => onOpen(audit.id)}>{displayDate(audit.created_at)}</button></td>
        <td><Status status={audit.status} /></td><td className="numeric">{audit.score ?? "—"}</td>
        <td className="row-action"><button type="button" className="icon-button" aria-label={`Open audit from ${displayDate(audit.created_at)}`} onClick={() => onOpen(audit.id)}><Icon name="arrow" /></button></td>
      </tr>)}</tbody>
    </table></div> : <Empty title="No audits yet" icon="activity" />}
    {olderButton}
  </section>;
}

function SiteView({ website, auditId, resultTab, onNavigate, onEdit, onSiteChange, onUnauthorized, onActivityChange }: {
  website: Website;
  auditId?: string;
  resultTab?: string;
  onNavigate: (view: View) => void;
  onEdit: (site: Website) => void;
  onSiteChange: (website: Website) => void;
  onUnauthorized: () => void;
  onActivityChange: () => void;
}) {
  const [busy, setBusy] = useState("");
  const [actionError, setActionError] = useState("");
  const [confirmArchive, setConfirmArchive] = useState(false);
  const history = useResource<Audit[]>(`${websitePath(website.id)}/audits`, onUnauthorized, pollRuns);
  const detail = useResource<AuditDetail>(auditId ? auditPath(auditId) : null, onUnauthorized, inProgress);
  const [olderAudits, setOlderAudits] = useState<Audit[]>([]);
  const [historyExhausted, setHistoryExhausted] = useState(false);
  const audits = [...new Map([...olderAudits, ...(history.data || [])].map((run) => [run.id, run])).values()].sort(newestFirst);
  const active = audits.some(inProgress);
  const latest = audits.find(hasResult);
  const audit = detail.data;

  async function act(action: string, perform: () => Promise<void>) {
    if (busy) return;
    setBusy(action);
    setActionError("");
    try {
      await perform();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
      else setActionError(errorMessage(error));
    } finally {
      setBusy("");
    }
  }
  function openAudit(id: string) {
    setActionError("");
    onNavigate({ kind: "audit", websiteId: website.id, auditId: id });
  }
  function runAudit() {
    return act("audit", async () => {
      const run = await api<Audit>(`${websitePath(website.id)}/audits`, { method: "POST", body: "{}" });
      history.update((runs) => runs.some((previous) => previous.id === run.id) ? runs : [run, ...runs]);
      history.refresh();
      onActivityChange();
      openAudit(run.id);
    });
  }
  function loadOlder() {
    return act("history", async () => {
      const cursor = audits.at(-1)?.id;
      if (!cursor) return;
      const runs = await api<Audit[]>(`${websitePath(website.id)}/audits?before=${encodeURIComponent(cursor)}`);
      setOlderAudits((previous) => [...previous, ...runs]);
      setHistoryExhausted(runs.length < 50);
    });
  }
  const olderButton = !historyExhausted && (history.data?.length || 0) >= 50 && <div className="history-controls">
    <button type="button" className="button secondary" disabled={Boolean(busy)} onClick={() => { void loadOlder(); }}>{busy === "history" ? "Loading older audits…" : "Load older audits"}</button>
  </div>;
  function changeArchive() {
    return act("archive", async () => {
      const updated = await api<Website>(websitePath(website.id), { method: "PATCH", body: JSON.stringify({ archived: !website.archived }) });
      setConfirmArchive(false);
      onSiteChange(updated);
    });
  }
  const runButton = !website.archived && <button className="button primary" type="button" disabled={Boolean(busy) || active} onClick={() => { void runAudit(); }}><Icon name="play" />{busy === "audit" ? "Starting…" : active ? "Audit in progress" : "Run audit"}</button>;
  const back = auditId
    ? { kind: "website" as const, websiteId: website.id }
    : { kind: website.archived ? "archived" as const : "active" as const };

  return <>
    <button className="back-link" onClick={() => { setActionError(""); onNavigate(back); }}><Icon name="back" size={16} />{auditId ? website.name : website.archived ? "Archived websites" : "Websites"}</button>
    {auditId ? <>
      <div className="page-heading"><div><div className="title-row"><h1>Audit results</h1>{audit && <Status status={audit.status} />}</div><p>{audit?.website_name || website.name}{audit && ` · ${displayDate(audit.created_at)}`}</p>{audit?.url && <p className="audited-url">{audit.url}</p>}</div>
        {audit?.result && <button type="button" className="button primary" disabled={Boolean(busy)} onClick={() => { void act("report", () => downloadReport(audit.id)); }}><Icon name="download" />{busy === "report" ? "Downloading…" : "Download PDF"}</button>}
      </div>
      {actionError && <ErrorBanner message={actionError} />}
      {detail.error && <ErrorBanner message={detail.error} retry={detail.refresh} />}
      {!audit && !detail.error && <LoadingSkeleton className="detail-skeleton" label="Loading audit results…" rows={4} />}
      {audit && inProgress(audit) && <AuditProgress status={audit.status === "queued" ? "queued" : "running"} websiteName={audit.website_name || website.name} />}
      {audit?.status === "failed" && <div className="panel"><Empty title="Audit failed" icon="alert"><p>{audit.error || "No results were saved for this run."}</p>{runButton}</Empty></div>}
      {audit && (audit.result || hasResult(audit)) && <AuditResult key={audit.id} audit={audit} audits={audits} olderButton={olderButton} initialTab={resultTab} />}
    </> : <>
      <div className="page-heading"><div><div className="title-row"><h1>{website.name}</h1>{website.archived && <span className="status status-partial"><i />Archived</span>}</div>
        <p><a href={website.url} target="_blank" rel="noreferrer">{website.url}<Icon name="external" size={15} /></a></p></div>
        <div className="tools">
          <button className="button secondary" type="button" disabled={Boolean(busy)} onClick={() => onEdit(website)}><Icon name="edit" />Edit</button>
          <button className="button secondary" type="button" disabled={Boolean(busy)} onClick={() => website.archived ? void changeArchive() : setConfirmArchive(true)}><Icon name={website.archived ? "refresh" : "archive"} />{website.archived ? "Restore" : "Archive"}</button>
          {runButton}
        </div>
      </div>
      {actionError && !confirmArchive && <ErrorBanner message={actionError} />}
      {latest && <button className="latest-run" type="button" onClick={() => openAudit(latest.id)}><span className="metric-icon"><Icon name="activity" size={22} /></span><span><strong>Latest audit</strong><small>{displayDate(latest.created_at)}</small></span><strong className="latest-score">{latest.score ?? "—"}<small>/ 100</small></strong><Icon name="arrow" /></button>}
      {history.error && <ErrorBanner message={history.error} retry={history.refresh} />}
      {history.data ? <AuditHistory audits={audits} onOpen={openAudit} olderButton={olderButton} /> :
        !history.error && <LoadingSkeleton className="detail-skeleton" label="Loading audit history…" rows={5} />}
      {confirmArchive && <Modal title="Archive website?" close={() => { setConfirmArchive(false); setActionError(""); }}>
        <div className="modal-form"><p>{website.name} will move to the archive. Its audit history will remain accessible.</p>
          {actionError && <ErrorBanner message={actionError} />}
          <div className="modal-actions"><button className="button secondary" type="button" onClick={() => { setConfirmArchive(false); setActionError(""); }}>Cancel</button>
          <button className="button primary" type="button" disabled={Boolean(busy)} onClick={() => { void changeArchive(); }}>{busy ? "Archiving…" : "Archive website"}</button></div>
        </div>
      </Modal>}
    </>}
  </>;
}

function Dashboard({ session, onSignedOut }: { session: Session; onSignedOut: () => void }) {
  const websites = useResource<Website[]>("/websites", onSignedOut);
  const [view, navigate] = useState<View>({ kind: "dashboard" });
  const [editor, setEditor] = useState<{ website?: Website } | null>(null);
  const [signOutError, setSignOutError] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const [tourOpen, setTourOpen] = useState(shouldShowTour);
  const [activity, setActivity] = useState<(Audit & { website_name: string; website_url: string })[]>();
  const [activityError, setActivityError] = useState("");
  const [activityAttempt, setActivityAttempt] = useState(0);
  const [issueAttempt, setIssueAttempt] = useState(0);
  const [issueSummary, setIssueSummary] = useState<{ auditId: string; status: "loading" | "ready" | "unavailable"; count?: number } | null>(null);
  const [auditBusy, setAuditBusy] = useState("");
  const [auditError, setAuditError] = useState("");
  const selected = "websiteId" in view ? websites.data?.find((website) => website.id === view.websiteId) : undefined;
  const archiveSelected = view.kind === "archived" || Boolean(selected?.archived);
  const openWebsite = (site: Website) => navigate({ kind: "website", websiteId: site.id });
  const routeKey = [view.kind, selected?.id || "", view.kind === "audit" ? view.auditId || "" : "", view.kind === "audit" ? view.resultTab || "" : ""].join(":");
  const routeStageRef = useRef<HTMLDivElement>(null);
  const previousRouteKey = useRef(routeKey);
  const websiteIds = (websites.data || []).map((site) => site.id).join(",");
  const activityRef = useRef(activity);
  activityRef.current = activity;
  const latestResult = activity?.find(hasResult);
  const latestResultId = latestResult?.id;
  const currentIssueSummary = latestResult && issueSummary?.auditId === latestResult.id ? issueSummary : undefined;

  useLayoutEffect(() => {
    if (previousRouteKey.current === routeKey) return;
    previousRouteKey.current = routeKey;
    const element = routeStageRef.current;
    if (!element) return;
    element.classList.remove("route-stage-enter");
    void element.offsetWidth;
    element.classList.add("route-stage-enter");
  }, [routeKey]);

  useEffect(() => {
    setAuditError("");
  }, [view.kind, "websiteId" in view ? view.websiteId : ""]);

  useEffect(() => {
    if (!websites.data) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const refreshLatest = Boolean(activityRef.current?.some(inProgress));
    const sites = websites.data;
    setActivityError("");
    Promise.all(sites.map(async (site) => {
      const all: Audit[] = [];
      let page = await api<Audit[]>(`${websitePath(site.id)}/audits`, { signal: controller.signal });
      all.push(...page);
      while (!refreshLatest && page.length === 50 && !controller.signal.aborted) {
        page = await api<Audit[]>(`${websitePath(site.id)}/audits?before=${encodeURIComponent(page[page.length - 1].id)}`, { signal: controller.signal });
        all.push(...page);
      }
      return all.map((audit) => ({ ...audit, website_name: site.name, website_url: site.url }));
    })).then((rows) => {
      if (!controller.signal.aborted) {
        const fetched = rows.flat();
        const next = refreshLatest
          ? [...new Map([...fetched, ...(activityRef.current || []).filter((audit) => !fetched.some((item) => item.id === audit.id))].map((audit) => [audit.id, audit])).values()].sort(newestFirst)
          : fetched.sort(newestFirst);
        setActivity(next);
        if (next.some(inProgress) || refreshLatest) {
          timer = window.setTimeout(() => setActivityAttempt((value) => value + 1), 2000);
        }
      }
    }).catch((error) => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) onSignedOut();
      else setActivityError(errorMessage(error));
    });
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [websiteIds, activityAttempt, websites.data, onSignedOut]);

  useEffect(() => {
    if (!latestResultId) {
      setIssueSummary(null);
      return;
    }
    const controller = new AbortController();
    setIssueSummary({ auditId: latestResultId, status: "loading" });
    api<AuditDetail>(auditPath(latestResultId), { signal: controller.signal }).then((detail) => {
      if (!controller.signal.aborted) {
        setIssueSummary(detail.result
          ? { auditId: latestResultId, status: "ready", count: detail.result.findings.length }
          : { auditId: latestResultId, status: "unavailable" });
      }
    }).catch((error) => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) onSignedOut();
      else setIssueSummary({ auditId: latestResultId, status: "unavailable" });
    });
    return () => controller.abort();
  }, [latestResultId, issueAttempt, onSignedOut]);

  async function startAudit(website: Website) {
    if (auditBusy) return;
    setAuditBusy(website.id);
    setAuditError("");
    try {
      const run = await api<Audit>(`${websitePath(website.id)}/audits`, { method: "POST", body: "{}" });
      setActivity((rows) => rows ? [{ ...run, website_name: website.name, website_url: website.url }, ...rows] : rows);
      setActivityAttempt((value) => value + 1);
      navigate({ kind: "audit", websiteId: website.id, auditId: run.id });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onSignedOut();
      else setAuditError(errorMessage(error));
    } finally {
      setAuditBusy("");
    }
  }
  function updateWebsite(website: Website) {
    websites.update((all) => {
      if (all.some((site) => site.id === website.id)) return all.map((site) => site.id === website.id ? website : site);
      return [website, ...all];
    });
    websites.refresh();
  }

  const closeTour = useCallback(() => setTourOpen(false), []);

  async function signOut() {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError("");
    try {
      await api("/session", { method: "DELETE" });
      onSignedOut();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onSignedOut();
      else setSignOutError(errorMessage(error));
    } finally {
      setSigningOut(false);
    }
  }

  return <div className="shell">
    <aside className="sidebar">
      <Brand />
      <div className="navigation"><span className="navigation-label">Workspace</span>
        <nav aria-label="Workspace">
          <button aria-current={view.kind === "dashboard" ? "page" : undefined} type="button" onClick={() => navigate({ kind: "dashboard" })}><Icon name="activity" />Dashboard</button>
          <button aria-current={view.kind === "active" || view.kind === "website" || view.kind === "audit" ? "page" : undefined} type="button" onClick={() => navigate({ kind: "active" })}><Icon name="globe" />Websites</button>
          <button aria-current={view.kind === "new-audit" ? "page" : undefined} type="button" onClick={() => navigate({ kind: "new-audit" })}><Icon name="play" />New audit</button>
          <button aria-current={view.kind === "compare" ? "page" : undefined} type="button" onClick={() => navigate({ kind: "compare" })}><Icon name="compare" />Compare</button>
          <button aria-current={view.kind === "reports" ? "page" : undefined} type="button" onClick={() => navigate({ kind: "reports" })}><Icon name="download" />Reports</button>
          <button aria-current={archiveSelected ? "page" : undefined} type="button" onClick={() => navigate({ kind: "archived" })}><Icon name="archive" />Archive</button>
        </nav>
      </div>
      <div className="identity"><span className="avatar" aria-hidden="true">{session.email.slice(0, 2).toUpperCase()}</span><span><strong>Staff account</strong><small title={session.email}>{session.email}</small></span>
        <button className="icon-button" type="button" aria-label="Sign out" title="Sign out" disabled={signingOut} onClick={() => { void signOut(); }}><Icon name="logout" /></button>
      </div>
    </aside>
    <div className="main-area">
      <header className="topbar"><span className="workspace-brand"><span>{displayWorkspace(session.workspace).slice(0, 2).toUpperCase()}</span>{displayWorkspace(session.workspace)}</span><span className="topbar-section"><Icon name="arrow" size={14} />{({ dashboard: "Overview", active: "Websites", archived: "Archive", "new-audit": "New audit", compare: "Compare", reports: "Reports", website: selected?.name || "Website", audit: "Audit results" } as Record<string, string>)[view.kind]}</span></header>
      <main className="content">
        {signOutError && <ErrorBanner message={signOutError} retry={() => { void signOut(); }} />}
        {websites.error && <ErrorBanner message={websites.error} retry={websites.refresh} />}
        {!websites.data && !websites.error && <LoadingSkeleton className="workspace-skeleton" label="Loading websites…" rows={5} />}
        {activityError && !["archived", "dashboard", "compare", "reports"].includes(view.kind) && <ErrorBanner message={activityError} retry={() => setActivityAttempt((value) => value + 1)} />}
        {auditError && <ErrorBanner message={auditError} />}
        <div ref={routeStageRef} className="route-stage route-stage-enter">
        {websites.data && view.kind === "dashboard" && <DashboardHome websites={websites.data} audits={activity} issueCount={currentIssueSummary?.status === "ready" ? currentIssueSummary.count : null} issueLoading={currentIssueSummary?.status === "loading" || Boolean(latestResult && !currentIssueSummary)} issueUnavailable={currentIssueSummary?.status === "unavailable"} auditError={activityError} onRetryAudits={() => setActivityAttempt((value) => value + 1)} onRetryIssueCount={() => setIssueAttempt((value) => value + 1)} onOpenWebsite={openWebsite} onOpenAudit={(audit) => navigate({ kind: "audit", websiteId: audit.website_id, auditId: audit.id })} onAddWebsite={() => setEditor({})} onStartAudit={() => navigate({ kind: "new-audit" })} onViewWebsites={() => navigate({ kind: "active" })} />}
        {websites.data && view.kind === "new-audit" && <section className="library-page"><div className="page-heading"><div><h1>Start an audit</h1><p>Choose a website in your workspace to start a scan.</p></div><button className="button secondary" onClick={() => setEditor({})}><Icon name="plus" />Add website</button></div>{websites.data.filter((site) => !site.archived).map((site) => <article className="launch-site" key={site.id}><div><strong>{site.name}</strong><small>{site.url}</small></div><button className="button primary" type="button" disabled={Boolean(auditBusy)} onClick={() => { void startAudit(site); }}><Icon name="play" />{auditBusy === site.id ? "Starting…" : "Run audit"}</button></article>)}{!websites.data.some((site) => !site.archived) && <Empty title="Add a website first" icon="globe"><p>Add a public site you own or have permission to audit.</p><button className="button primary" onClick={() => setEditor({})}>Add website</button></Empty>}</section>}
        {websites.data && (view.kind === "compare" || view.kind === "reports") && <section className="library-page">
          <div className="page-heading"><div><h1>{view.kind === "compare" ? "Compare audits" : "Reports"}</h1><p>{view.kind === "compare" ? "Choose a completed audit to compare it with an earlier run for the same website." : "Open a completed audit to review and download its report."}</p></div></div>
          {activityError && <ErrorBanner message={activityError} retry={() => setActivityAttempt((value) => value + 1)} />}
          {activity ? activity.some(hasResult) ? <div className="panel library-list">{activity.filter((audit) => hasResult(audit)).map((audit) => <article className="launch-site" key={audit.id}>
            <div><strong>{audit.website_name}</strong><small>{new Date(audit.created_at).toLocaleString()} · {audit.status} · Score {audit.score ?? "—"}</small></div>
            <button className="button secondary" onClick={() => navigate({ kind: "audit", websiteId: audit.website_id, auditId: audit.id, resultTab: view.kind === "compare" ? "Compare" : "Findings" })}>{view.kind === "compare" ? "Choose baseline" : "Open report"}<Icon name="arrow" /></button>
          </article>)}</div> : <Empty title={view.kind === "compare" ? "No completed audits to compare" : "No reports yet"} icon={view.kind === "compare" ? "compare" : "download"}><p>Completed audits will appear here when a scan finishes.</p></Empty> : activityError ? null : <LoadingSkeleton className="detail-skeleton" label="Loading audit history…" rows={5} />}
        </section>}
        {websites.data && (selected
          ? <SiteView key={selected.id} website={selected} auditId={view.kind === "audit" ? view.auditId : undefined} resultTab={view.kind === "audit" ? view.resultTab : undefined} onNavigate={navigate} onEdit={(website) => setEditor({ website })} onSiteChange={updateWebsite} onUnauthorized={onSignedOut} onActivityChange={() => setActivityAttempt((value) => value + 1)} />
          : (view.kind === "active" || view.kind === "archived") && <WebsiteList key={archiveSelected ? "archived" : "active"} websites={websites.data} archived={archiveSelected} onOpen={openWebsite} onAdd={() => setEditor({})} onNavigate={navigate} />)}
        </div>
      </main>
    </div>
    {editor && <WebsiteEditor site={editor.website} onUnauthorized={onSignedOut} onClose={() => setEditor(null)} onSave={(website) => {
      setEditor(null);
      updateWebsite(website);
      if (!editor.website) openWebsite(website);
    }} />}
    {tourOpen && <GuidedTour onClose={closeTour} />}
  </div>;
}

function App() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const onSignedOut = useCallback(() => setSession(null), []);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    api<Session>("/session", { signal: controller.signal }).then(setSession).catch((error) => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) setSession(null);
      else setError(errorMessage(error));
    });
    return () => controller.abort();
  }, [attempt]);
  if (error) return <main className="boot"><Brand /><ErrorBanner message={error} retry={() => setAttempt((value) => value + 1)} /></main>;
  if (session === undefined) return <main className="boot"><Brand /><LoadingSkeleton className="boot-skeleton" label="Loading workspace…" rows={2} /></main>;
  if (session === null) return <SignIn onSignedIn={setSession} />;
  return <Dashboard session={session} onSignedOut={onSignedOut} />;
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
