import type { ComponentType, ReactNode } from "react";
import { ArrowRight, CircleAlert } from "lucide-react";
import { followLink } from "../../app/navigation";
import { workspacePath } from "../../app/routes";
import { Button, LoadingState } from "../../components/ui";

export type PatientIcon = ComponentType<{ size?: number; "aria-hidden"?: boolean }>;

export function PatientLink({ section, children, className = "patient-link", query = "", current }: {
  section: string; children: ReactNode; className?: string; query?: string; current?: boolean;
}) {
  return <a className={className} href={workspacePath("PATIENT", section) + query} onClick={followLinkEvent}
    aria-current={current ? "page" : undefined}>
    {children}
  </a>;
}

const followLinkEvent: React.MouseEventHandler<HTMLAnchorElement> = event => followLink(event);

export function PatientHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return <header className="patient-page-header">
    <div><h1>{title}</h1>{description && <p>{description}</p>}</div>
    {actions && <div className="patient-actions">{actions}</div>}
  </header>;
}

export function PatientPanel({ title, icon: Icon, link, children, className = "" }: {
  title: string; icon: PatientIcon; link?: { section: string; label: string }; children: ReactNode; className?: string;
}) {
  return <section className={`ds-card patient-panel ${className}`}>
    <header className="patient-panel-heading">
      <div className="patient-title"><span className="patient-icon"><Icon size={20} aria-hidden /></span><h2>{title}</h2></div>
      {link && <PatientLink section={link.section}>{link.label}<ArrowRight size={15} aria-hidden /></PatientLink>}
    </header>
    {children}
  </section>;
}

export function EmptyState({ icon: Icon, title, children, actions }: {
  icon: PatientIcon; title: string; children: ReactNode; actions?: ReactNode;
}) {
  return <div className="patient-empty">
    <span className="patient-icon"><Icon size={23} aria-hidden /></span>
    <div><strong>{title}</strong><p>{children}</p></div>
    {actions}
  </div>;
}

export function PatientResult({ loading, error, reload, label, children }: {
  loading: boolean; error?: string; reload: () => void; label: string; children: ReactNode;
}) {
  if (loading) return <LoadingState label={label} />;
  if (error) return <div className="ds-card patient-panel patient-stack">
    <div className="patient-alert" role="alert"><CircleAlert size={18} aria-hidden />{error}</div>
    <div><Button variant="outline" onClick={reload}>Try again</Button></div>
  </div>;
  return children;
}

export function Feedback({ message, error }: { message?: string; error?: string }) {
  return <>{message && <p className="patient-toast" role="status">{message}</p>}
    {error && <p className="patient-alert" role="alert">{error}</p>}</>;
}

export function StatusBadge({ value, label }: { value: string; label?: string }) {
  return <span className="patient-badge" data-status={value}>{label ?? value.toLowerCase().replaceAll("_", " ")}</span>;
}
