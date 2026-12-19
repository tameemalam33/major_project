import { Building2, CalendarDays, Newspaper, ShieldCheck, Stethoscope, Users } from "lucide-react";
import type { Role } from "../../app/routes";
import { useProtectedResource } from "../../lib/protectedResource";
import { Header, Panel, ResourceState, SectionLink } from "./AdminUI";
import { adminDate, roleNames } from "./adminData";

interface PlatformStats {
  total_organizations: number;
  approved_organizations: number;
  pending_applications: number;
  total_doctors: number;
  verified_doctors: number;
  total_nurses: number;
  verified_nurses: number;
  total_patients: number;
  total_appointments: number;
  active_accounts: number;
  total_accounts: number;
  pending_stories: number;
  published_stories: number;
  recent_accounts: { id: number; name: string; role: Role; date_joined: string }[];
}

const integer = new Intl.NumberFormat();
const queueCount = (value: number, singular: string, plural: string) => `${integer.format(value)} ${value === 1 ? singular : plural}`;

function OverviewContent({ stats }: { stats: PlatformStats }) {
  const unverified = stats.total_doctors + stats.total_nurses - stats.verified_doctors - stats.verified_nurses;
  const metrics = [
    { label: "Organizations", value: stats.total_organizations, detail: `${integer.format(stats.approved_organizations)} approved`, icon: Building2 },
    { label: "Professionals", value: stats.total_doctors + stats.total_nurses, detail: `${integer.format(stats.verified_doctors + stats.verified_nurses)} verified`, icon: Stethoscope },
    { label: "Accounts", value: stats.total_accounts, detail: `${integer.format(stats.active_accounts)} active`, icon: Users },
    { label: "Appointments", value: stats.total_appointments, detail: queueCount(stats.total_patients, "patient account", "patient accounts"), icon: CalendarDays },
  ];
  return <>
    <dl className="sa-metrics">{metrics.map(({ label, value, detail, icon: Icon }) => <div className="ds-card sa-metric" key={label}>
      <dt><span className="sa-icon" aria-hidden><Icon size={20} /></span>{label}</dt>
      <dd><strong>{integer.format(value)}</strong><span>{detail}</span></dd>
    </div>)}</dl>
    <div className="sa-panels">
      <Panel title="Review queues" icon={ShieldCheck}>
        <ul className="sa-panel-list">
          <li><SectionLink section="organizations"><div><strong>Organization applications</strong><span className="sa-muted">{queueCount(stats.pending_applications, "pending application", "pending applications")}</span></div></SectionLink></li>
          <li><SectionLink section="verification"><div><strong>Professional verification</strong><span className="sa-muted">{queueCount(unverified, "unverified profile", "unverified profiles")}</span></div></SectionLink></li>
          <li><SectionLink section="stories"><div><strong>Content moderation</strong><span className="sa-muted">
            {queueCount(stats.pending_stories, "story awaiting review", "stories awaiting review")} · {integer.format(stats.published_stories)} published
          </span></div></SectionLink></li>
        </ul>
      </Panel>
      <Panel title="Recently registered accounts" icon={Users}>
        {stats.recent_accounts.length ? <ul className="sa-panel-list">{stats.recent_accounts.map(account => <li className="sa-account-row" key={account.id}>
          <div><strong>{account.name}</strong><span className="sa-muted">{roleNames[account.role]}</span></div>
          <time className="sa-muted" dateTime={account.date_joined}>{adminDate(account.date_joined)}</time>
        </li>)}</ul> : <p>No accounts have been registered.</p>}
        <SectionLink section="users">Open account directory</SectionLink>
      </Panel>
    </div>
  </>;
}

export default function AdminOverview() {
  const query = useProtectedResource<PlatformStats>("/superadmin/stats/");
  return <div className="sa-stack">
    <div className="sa-hero">
      <Header title="Platform Control Center">Review healthcare organizations, professional credentials, accounts and content across Mediqo.</Header>
      <span className="sa-hero-symbol"><Newspaper aria-hidden /></span>
    </div>
    <ResourceState {...query} label="Loading platform overview…">
      {query.data && <OverviewContent stats={query.data} />}
    </ResourceState>
  </div>;
}
