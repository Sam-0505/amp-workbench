import { useEffect, useRef, type ReactNode } from 'react';

export const number = (n: number | null | undefined) => n == null ? '—' : new Intl.NumberFormat().format(n);
export const seconds = (n: number | null | undefined) => n == null ? '—' : n < 60 ? `${n.toFixed(1)}s` : `${(n / 60).toFixed(1)} min`;
export const date = (n: number) => new Date(n * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
export const taskName = (task: string) => task.replace(/^cube_/, '').replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
export const errorMessage = (error: unknown) => error instanceof Error ? error.message : String(error);

export function Icon({ name, size = 20 }: { name: string; size?: number }) {
  const paths: Record<string, ReactNode> = {
    experiments: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><path d="M14 17.5h7m-3.5-3.5v7" /></>,
    configurations: <><path d="M4 6h16M4 12h16M4 18h16" /><circle cx="9" cy="6" r="2" /><circle cx="16" cy="12" r="2" /><circle cx="8" cy="18" r="2" /></>,
    compare: <><path d="M5 20V10m7 10V4m7 16V8" /><path d="M3 20h18" /></>,
    plus: <path d="M12 5v14M5 12h14" />,
    import: <><path d="M12 3v12m-4-4 4 4 4-4" /><path d="M4 15v5h16v-5" /></>,
    search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 5 5" /></>,
    close: <path d="m6 6 12 12M18 6 6 18" />,
    play: <path d="m8 5 11 7-11 7Z" />,
    check: <path d="m5 12 4 4L19 6" />,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
    file: <><path d="M14 3H5v18h14V8Z" /><path d="M14 3v5h5M8 12h8m-8 4h6" /></>,
    robot: <><rect x="4" y="7" width="16" height="13" rx="3" /><path d="M12 3v4M2 12h2m16 0h2M8 16h8" /><circle cx="8.5" cy="11.5" r=".5" /><circle cx="15.5" cy="11.5" r=".5" /></>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] ?? paths.file}</svg>;
}

export function Status({ value }: { value: string }) {
  return <span className={`status status-${value}`}><span />{value.replaceAll('_', ' ')}</span>;
}

export function Empty({ title, children, icon = 'experiments' }: { title: string; children?: ReactNode; icon?: string }) {
  return <div className="empty"><div className="empty-icon"><Icon name={icon} size={28} /></div><h3>{title}</h3>{children && <p>{children}</p>}</div>;
}

export function Modal({ title, subtitle, onClose, children }: { title: string; subtitle: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} onCancel={onClose} onClick={event => { if (event.target === event.currentTarget) onClose(); }} aria-labelledby="modal-title">
    <div className="modal-header"><div><h2 id="modal-title">{title}</h2><p>{subtitle}</p></div><button className="icon-button" aria-label="Close dialog" onClick={onClose}><Icon name="close" /></button></div>
    {children}
  </dialog>;
}
