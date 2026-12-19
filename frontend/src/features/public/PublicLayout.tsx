import { useEffect, useRef, type ComponentPropsWithoutRef, type ReactNode } from "react";
import { ArrowUpRight, HeartPulse, Menu, Moon, Sun, X } from "lucide-react";
import { Button, LoadingState } from "../../components/ui";
import { followLink, useLocation } from "../../app/navigation";
import { workspacePath, type Role } from "../../app/routes";
import "./public.css";

type LinkProps = ComponentPropsWithoutRef<"a"> & { onNavigate?: () => void };

export function PublicLink({ onNavigate, onClick, ...props }: LinkProps) {
  return <a {...props} onClick={event => {
    onClick?.(event);
    followLink(event, onNavigate);
  }} />;
}

export function Brand() {
  return <PublicLink href="/" className="public-brand" aria-label="Mediqo home">
    <span><HeartPulse size={21} aria-hidden="true" /></span>Mediqo
  </PublicLink>;
}

const sections = [
  { href: "/", label: "Home" },
  { href: "/doctors", label: "Find doctors" },
  { href: "/hospitals", label: "Hospitals" },
  { href: "/#home-care", label: "Home Care" },
  { href: "/#health-vault", label: "Health Vault" },
  { href: "/stories", label: "Healthcare stories" },
  { href: "/#organizations", label: "For organizations" },
];

export function PublicLayout({ theme, role, onToggleTheme, children }: {
  theme: "light" | "dark";
  role?: Role;
  onToggleTheme: () => void;
  children: ReactNode;
}) {
  const location = useLocation();
  const url = new URL(location, window.location.origin);
  const drawer = useRef<HTMLDialogElement>(null);
  const lastPage = useRef(url.pathname);
  const main = useRef<HTMLElement>(null);
  const closeDrawer = () => drawer.current?.close();

  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 76rem)");
    const closeOnDesktop = () => { if (desktop.matches) drawer.current?.close(); };
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, []);

  useEffect(() => {
    drawer.current?.close();
    if (lastPage.current !== url.pathname) {
      lastPage.current = url.pathname;
      main.current?.focus({ preventScroll: true });
    }
    if (/^#[a-z-]+$/.test(url.hash)) {
      const frame = requestAnimationFrame(() => document.getElementById(url.hash.slice(1))?.scrollIntoView());
      return () => cancelAnimationFrame(frame);
    }
  }, [url.pathname, url.hash]);

  function active(href: string) {
    if (href.includes("#")) return location === href;
    if (href === "/") return url.pathname === "/" && !url.hash;
    return url.pathname === href || url.pathname.startsWith(href + "/");
  }

  const links = (onNavigate?: () => void) => <nav aria-label="Public navigation" className="public-nav">
    {sections.map(item => <PublicLink key={item.href} href={item.href}
      aria-current={active(item.href) ? (item.href.includes("#") ? "location" : "page") : undefined}
      onNavigate={onNavigate}>{item.label}</PublicLink>)}
  </nav>;
  const actions = (onNavigate?: () => void) => <div className="public-actions">
    {role ? <PublicLink href={workspacePath(role)} onNavigate={onNavigate} className="ds-button primary">My workspace</PublicLink> : <>
      <PublicLink href="/sign-in" onNavigate={onNavigate} className="ds-button ghost">Sign in</PublicLink>
      <PublicLink href="/sign-in?mode=signup" onNavigate={onNavigate} className="ds-button primary">Get started <ArrowUpRight size={16} aria-hidden="true" /></PublicLink>
    </>}
  </div>;

  return <div className="public-site" data-theme={theme}>
    <a href="#public-main" className="workspace-skip">Skip to content</a>
    <header className="public-header">
      <div className="public-container public-header-inner">
        <Brand />
        <div className="public-header-desktop">{links()}{actions()}</div>
        <Button type="button" icon variant="ghost" className="public-theme" onClick={onToggleTheme}
          aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"}>
          {theme === "dark" ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
        </Button>
        <Button icon variant="outline" className="public-menu-toggle" aria-label="Open navigation" aria-haspopup="dialog"
          onClick={() => drawer.current?.showModal()}><Menu size={22} aria-hidden="true" /></Button>
      </div>
    </header>
    <main id="public-main" className="public-main" tabIndex={-1} ref={main}>{children}</main>
    <footer className="public-footer">
      <div className="public-container public-footer-grid">
        <div><Brand /><p>Find healthcare professionals, book appointments, and manage your health documents.</p></div>
        <div><h2>Find care</h2>
          <PublicLink href="/doctors">Find doctors</PublicLink><PublicLink href="/hospitals">Find hospitals</PublicLink>
          <PublicLink href="/#home-care">Home Care</PublicLink>
        </div>
        <div><h2>Mediqo</h2>
          <PublicLink href="/#health-vault">Health Vault</PublicLink><PublicLink href="/stories">Healthcare stories</PublicLink>
          <PublicLink href="/organizations/apply">Organization application</PublicLink>
          <PublicLink href="/#faq">Frequently asked questions</PublicLink>
        </div>
      </div>
      <div className="public-container public-footer-note"><small>© Mediqo</small><small>Public support contact and legal pages are pending.</small></div>
    </footer>
    <dialog className="public-drawer" ref={drawer} aria-label="Public navigation menu">
      <div className="public-drawer-heading"><Brand />
        <Button variant="ghost" icon aria-label="Close navigation" onClick={closeDrawer}><X size={22} aria-hidden="true" /></Button>
      </div>
      {links(closeDrawer)}{actions(closeDrawer)}
    </dialog>
  </div>;
}

export function PublicLoading({ label }: { label: string }) {
  return <LoadingState label={label} />;
}

export function PublicStatus({ title, message, retry }: { title: string; message: string; retry?: () => void }) {
  return <div className="public-status ds-card">
    <h2>{title}</h2><p role={retry ? "alert" : undefined}>{message}</p>
    {retry && <Button variant="outline" onClick={retry}>Try again</Button>}
  </div>;
}
