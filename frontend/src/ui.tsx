import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { statusText, type RunStatus } from "./api";

const shapes = {
  activity: <path d="M2 12h5l3-7 4 14 3-7h5" />,
  globe: <><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18Z" /></>,
  archive: <><path d="M4 8v12h16V8M3 4h18v4H3zM10 12h4" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  arrow: <path d="m10 17 5-5-5-5" />,
  back: <path d="m14 6-6 6 6 6" />,
  logout: <path d="M10 4H4v16h6M9 12h11m-4-4 4 4-4 4" />,
  clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
  play: <path d="m8 4 13 8-13 8Z" />,
  edit: <path d="m4 20 1-5L16 4l4 4L9 19l-5 1ZM14 6l4 4" />,
  download: <path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4" />,
  external: <path d="M13 4h7v7M20 4l-9 9M10 5H4v15h15v-6" />,
  search: <><circle cx="10.5" cy="10.5" r="5.5" /><path d="m15 15 5 5" /></>,
  alert: <><path d="M12 3 2.5 20h19L12 3Z" /><path d="M12 9v4m0 3h.01" /></>,
  compare: <path d="M3 7h17m-4-4 4 4-4 4M21 17H4m4-4-4 4 4 4" />,
  list: <path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  refresh: <path d="M20 11a8 8 0 1 0-2 6M20 4v7h-7" />,
  layers: <path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5" />,
};
export type IconName = keyof typeof shapes;

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{shapes[name]}</svg>;
}

export function Brand() {
  return <div className="brand">
    <span className="brand-mark"><Icon name="activity" size={23} /></span>
    <span><strong>Digital Audit</strong><small>SM DIGITAL</small></span>
  </div>;
}

export function Status({ status }: { status: RunStatus }) {
  return <span className={`status status-${status}`}><i />{statusText(status)}</span>;
}

export function Empty({ title, children, icon = "globe" }: { title: string; children?: ReactNode; icon?: IconName }) {
  return <div className="empty"><span className="empty-icon"><Icon name={icon} size={24} /></span><h3>{title}</h3>{children}</div>;
}

export function ErrorBanner({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="error-banner" role="alert"><Icon name="alert" /><span>{message}</span>{retry && <button type="button" className="button secondary compact" onClick={retry}>Retry</button>}</div>;
}

export function Modal({ title, children, close, initialFocus }: {
  title: string; children: ReactNode; close: () => void; initialFocus?: RefObject<HTMLElement | null>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    initialFocus?.current?.focus();
    return () => element?.close();
  }, [initialFocus]);
  return <dialog ref={dialog} aria-labelledby="modal-title" onCancel={(event) => { event.preventDefault(); close(); }}>
    <div className="modal-header"><h2 id="modal-title">{title}</h2><button className="icon-button" type="button" onClick={close} aria-label="Close dialog"><Icon name="close" /></button></div>
    {children}
  </dialog>;
}
