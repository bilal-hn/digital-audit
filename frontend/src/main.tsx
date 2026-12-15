import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  api, ApiError, auditPath, displayDate, downloadReport, errorMessage, hasResult, hostname,
  inProgress, newestFirst, websitePath, type Audit, type AuditDetail, type Session, type Website,
} from "./api";
import { AuditResult } from "./AuditResult";
import { Brand, Empty, ErrorBanner, Icon, Modal, Status } from "./ui";
import "./style.css";

type View = { kind: "active" | "archived" } | { kind: "website" | "audit"; websiteId: string; auditId?: string };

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

function SiteView({ website, auditId, onNavigate, onEdit, onSiteChange, onUnauthorized }: {
  website: Website;
  auditId?: string;
  onNavigate: (view: View) => void;
  onEdit: (site: Website) => void;
  onSiteChange: (website: Website) => void;
  onUnauthorized: () => void;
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
      {!audit && !detail.error && <div className="panel loading" role="status">Loading audit…</div>}
      {audit && inProgress(audit) && <div className="panel" role="status"><Empty title={audit.status === "queued" ? "Audit queued" : "Audit in progress"} icon="activity"><p>Results will appear when this run finishes.</p></Empty></div>}
      {audit?.status === "failed" && <div className="panel"><Empty title="Audit failed" icon="alert"><p>{audit.error || "No results were saved for this run."}</p>{runButton}</Empty></div>}
      {audit && (audit.result || hasResult(audit)) && <AuditResult key={audit.id} audit={audit} audits={audits} olderButton={olderButton} />}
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
        !history.error && <div className="panel loading" role="status">Loading audit history…</div>}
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
  const [view, navigate] = useState<View>({ kind: "active" });
  const [editor, setEditor] = useState<{ website?: Website } | null>(null);
  const [signOutError, setSignOutError] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const selected = "websiteId" in view ? websites.data?.find((website) => website.id === view.websiteId) : undefined;
  const archiveSelected = view.kind === "archived" || Boolean(selected?.archived);
  const openWebsite = (site: Website) => navigate({ kind: "website", websiteId: site.id });
  function updateWebsite(website: Website) {
    websites.update((all) => {
      if (all.some((site) => site.id === website.id)) return all.map((site) => site.id === website.id ? website : site);
      return [website, ...all];
    });
    websites.refresh();
  }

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
          <button aria-current={!archiveSelected ? "page" : undefined} type="button" onClick={() => navigate({ kind: "active" })}><Icon name="globe" />Websites</button>
          <button aria-current={archiveSelected ? "page" : undefined} type="button" onClick={() => navigate({ kind: "archived" })}><Icon name="archive" />Archive</button>
        </nav>
      </div>
      <div className="identity"><span className="avatar" aria-hidden="true">{session.email.slice(0, 2).toUpperCase()}</span><span><strong>Staff account</strong><small title={session.email}>{session.email}</small></span>
        <button className="icon-button" type="button" aria-label="Sign out" title="Sign out" disabled={signingOut} onClick={() => { void signOut(); }}><Icon name="logout" /></button>
      </div>
    </aside>
    <div className="main-area">
      <header className="topbar"><span className="workspace-brand"><span>{displayWorkspace(session.workspace).slice(0, 2).toUpperCase()}</span>{displayWorkspace(session.workspace)}</span><span className="topbar-section"><Icon name="arrow" size={14} />{archiveSelected ? "Archive" : "Websites"}</span></header>
      <main className="content">
        {signOutError && <ErrorBanner message={signOutError} retry={() => { void signOut(); }} />}
        {websites.error && <ErrorBanner message={websites.error} retry={websites.refresh} />}
        {!websites.data && !websites.error && <div className="panel loading" role="status">Loading websites…</div>}
        {websites.data && (selected
          ? <SiteView key={selected.id} website={selected} auditId={"auditId" in view ? view.auditId : undefined} onNavigate={navigate} onEdit={(website) => setEditor({ website })} onSiteChange={updateWebsite} onUnauthorized={onSignedOut} />
          : <WebsiteList key={archiveSelected ? "archived" : "active"} websites={websites.data} archived={archiveSelected} onOpen={openWebsite} onAdd={() => setEditor({})} onNavigate={navigate} />)}
      </main>
    </div>
    {editor && <WebsiteEditor site={editor.website} onUnauthorized={onSignedOut} onClose={() => setEditor(null)} onSave={(website) => {
      setEditor(null);
      updateWebsite(website);
      if (!editor.website) openWebsite(website);
    }} />}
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
  if (session === undefined) return <main className="boot" role="status"><Brand /><p>Loading workspace…</p></main>;
  if (session === null) return <SignIn onSignedIn={setSession} />;
  return <Dashboard session={session} onSignedOut={onSignedOut} />;
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
