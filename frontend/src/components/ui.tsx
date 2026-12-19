import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "outline" | "ghost" | "destructive";
  busy?: boolean;
  icon?: boolean;
};

export function Button({
  variant = "primary", busy = false, icon = false, className = "",
  type = "button", disabled, children, ...props
}: ButtonProps) {
  return (
    <button {...props} type={type} disabled={disabled || busy} aria-busy={busy || undefined}
      className={`ds-button ${variant}${icon ? " icon" : ""} ${className}`}>
      {busy && <span className="ds-spinner" aria-hidden="true" />}
      {children}
    </button>
  );
}

export function LoadingState({ label = "Loading workspace…" }: { label?: string }) {
  return (
    <div className="ds-card workspace-state" role="status" aria-live="polite">
      <p>{label}</p>
      <div className="ds-skeleton" aria-hidden="true" />
      <div className="ds-skeleton" aria-hidden="true" />
    </div>
  );
}

export function StatusPanel({ title, children, actions, error = false }: {
  title: string;
  children: ReactNode;
  actions?: ReactNode;
  error?: boolean;
}) {
  return (
    <section className="ds-card workspace-state">
      <h1>{title}</h1>
      <p role={error ? "alert" : undefined}>{children}</p>
      {actions && <div className="workspace-state-actions">{actions}</div>}
    </section>
  );
}

export function Dialog({ title, onDismiss, busy, children }: {
  title: string;
  onDismiss: () => void;
  busy?: boolean;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current;
    const trigger = document.activeElement;
    element?.showModal();
    return () => {
      element?.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);

  return (
    <dialog ref={dialog} className="ds-card ds-dialog" aria-labelledby={titleId}
      onCancel={event => { event.preventDefault(); if (!busy) onDismiss(); }}>
      <h2 id={titleId}>{title}</h2>
      {children}
    </dialog>
  );
}
