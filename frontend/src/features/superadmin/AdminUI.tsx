import { useState, type FormEvent, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { ArrowLeft, ArrowRight, ChevronRight, Search } from "lucide-react";
import { followLink } from "../../app/navigation";
import { workspacePath } from "../../app/routes";
import { Button, Dialog, LoadingState } from "../../components/ui";
import { protectedRequest } from "../../lib/protectedResource";
import { useClinicalAction } from "../clinical/ClinicalUI";
import { enumLabel } from "./adminData";

export function Header({ title, children }: { title: string; children: ReactNode }) {
  return <header className="sa-header"><h1 tabIndex={-1}>{title}</h1><p>{children}</p></header>;
}

export function SectionLink({ section, children }: { section: string; children: ReactNode }) {
  return <a className="sa-section-link" href={workspacePath("SUPER_ADMIN", section)} onClick={followLink}>
    {children}<ChevronRight size={17} aria-hidden />
  </a>;
}

export function Panel({ title, icon: Icon, action, children }: {
  title: string; icon: LucideIcon; action?: ReactNode; children: ReactNode;
}) {
  return <section className="ds-card sa-panel">
    <header className="sa-panel-heading"><span className="sa-icon"><Icon size={20} aria-hidden /></span><h2>{title}</h2>{action}</header>
    {children}
  </section>;
}

export function Badge({ value, text }: { value: string; text?: string }) {
  return <span className="sa-badge" data-status={value}>{text ?? enumLabel(value)}</span>;
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="ds-card sa-empty"><h2>{title}</h2><p>{children}</p></div>;
}

export function ResourceState({ loading, error, reload, label, children }: {
  loading: boolean; error?: string; reload: () => void; label: string; children: ReactNode;
}) {
  if (loading) return <LoadingState label={label} />;
  if (error) return <section className="ds-card sa-panel sa-stack" aria-label="Request error">
    <p className="sa-error" role="alert">{error}</p>
    <div><Button variant="outline" onClick={reload}>Try again</Button></div>
  </section>;
  return children;
}

export function Toast({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  if (!message) return null;
  return <aside className="ds-card sa-toast">
    <p role="status">{message}</p><Button variant="ghost" onClick={onDismiss}>Dismiss</Button>
  </aside>;
}

export function FactGrid({ values }: { values: [string, ReactNode][] }) {
  return <dl className="sa-facts">{values.filter(([, value]) => value !== undefined && value !== null && value !== "").map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

export function focusHeading() {
  requestAnimationFrame(() => document.querySelector<HTMLElement>(".superadmin h1")?.focus({ preventScroll: true }));
}

type Column<T> = { id: string; header: string; cell: (item: T) => ReactNode; primary?: boolean };

export function Table<T extends { id: number }>({ label, columns, items }: {
  label: string; columns: Column<T>[]; items: T[];
}) {
  return <div className="ds-card sa-table-card"><table className="sa-table" role="table" aria-label={label}>
    <thead role="rowgroup"><tr role="row">{columns.map(column =>
      <th key={column.id} role="columnheader" scope="col">{column.header}</th>)}</tr></thead>
    <tbody role="rowgroup">{items.map(item => <tr key={item.id} role="row">{columns.map(column => {
      const content = <><span className="sa-mobile-cell-label" aria-hidden>{column.header}</span>{column.cell(item)}</>;
      return column.primary ? <th key={column.id} role="rowheader" scope="row">{content}</th>
        : <td key={column.id} role="cell">{content}</td>;
    })}</tr>)}</tbody>
  </table></div>;
}

export function Filters({ children, onApply }: { children: ReactNode; onApply: (values: FormData) => void }) {
  return <form className="ds-card sa-filters" aria-label="Filters" onSubmit={event => {
    event.preventDefault();
    onApply(new FormData(event.currentTarget));
  }}>{children}<Button type="submit" variant="secondary"><Search size={17} aria-hidden />Apply filters</Button></form>;
}

export function Pagination({ page, hasNext, onPage }: { page: number; hasNext: boolean; onPage: (page: number) => void }) {
  if (page === 1 && !hasNext) return null;
  return <nav className="sa-pagination" aria-label="Result pages">
    <Button variant="outline" disabled={page === 1} onClick={() => onPage(page - 1)}><ArrowLeft size={16} aria-hidden />Previous</Button>
    <span aria-current="page">Page {page}</span>
    <Button variant="outline" disabled={!hasNext} onClick={() => onPage(page + 1)}>Next<ArrowRight size={16} aria-hidden /></Button>
  </nav>;
}

export interface Decision {
  label: string;
  endpoint: string;
  payload: Record<string, unknown>;
  method?: "POST" | "PATCH";
  warning?: string;
  destructive?: boolean;
  reason?: { field: string; required: boolean };
}

export function DecisionForm({ decision, onBack, onSuccess, onConflict }: {
  decision: Decision;
  onBack: () => void;
  onSuccess: (message: string) => void;
  onConflict?: () => void;
}) {
  const action = useClinicalAction();
  const [conflict, setConflict] = useState(false);
  const { reason } = decision;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reasonText = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
    if (reason?.required && !reasonText) {
      action.setError("Enter a reason for this decision.");
      return;
    }
    const body = reason ? { ...decision.payload, [reason.field]: reasonText } : decision.payload;
    void action.run(async signal => {
      try {
        return await protectedRequest<{ message?: string }>(decision.endpoint, {
          method: decision.method ?? "POST", signal, body: JSON.stringify(body),
        });
      } catch (error) {
        if (error instanceof Error && "status" in error && error.status === 409 && onConflict) setConflict(true);
        throw error;
      }
    }, result => onSuccess(result.message ?? "Decision saved."));
  }

  return <Dialog title={decision.label} busy={action.busy} onDismiss={onBack}>
    <form className="sa-stack sa-dialog-body" onSubmit={submit}>
      {decision.warning && <p>{decision.warning}</p>}
      {reason && <label className="sa-field">{reason.required ? "Review reason" : "Review reason (optional)"}
        <textarea className="ds-control" name="reason" rows={3} maxLength={2000} required={reason.required}
          disabled={action.busy || conflict} aria-describedby={action.error ? "sa-decision-error" : undefined} />
      </label>}
      {action.error && <p className="sa-error" id="sa-decision-error" role="alert">{action.error}</p>}
      {action.busy && <p className="sa-muted" role="status">Saving decision…</p>}
      <div className="ds-dialog-actions">
        <Button variant="outline" onClick={onBack} disabled={action.busy} autoFocus>Cancel</Button>
        {conflict ? <Button onClick={onConflict}>Reload results</Button>
          : <Button type="submit" variant={decision.destructive ? "destructive" : "primary"} busy={action.busy}>Confirm</Button>}
      </div>
    </form>
  </Dialog>;
}
