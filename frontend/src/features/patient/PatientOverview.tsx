import {
  Activity, ArrowRight, CalendarDays, CalendarCheck, Clock3, FileHeart, FolderLock,
  HeartPulse, Pill, ShieldCheck, Stethoscope,
} from "lucide-react";
import { appointmentStatus, categoryLabel, displayDate, displayTime } from "./patientData";
import { EmptyState, PatientLink, PatientPanel, PatientResult, StatusBadge } from "./PatientUI";
import { usePatientResource } from "./patientRequest";

type Overview = {
  stats: { total_appointments: number; upcoming_appointments: number; pending_appointments: number; completed_appointments: number };
  next_appointment: {
    id: number; doctor_name: string; organization_name: string; specialization: string;
    date: string; start_time: string; end_time: string; status: string;
  } | null;
  health: {
    recent_documents: { id: number; title: string; category: string; created_at: string }[];
    recent_prescriptions: { id: number; prescribed_date: string; created_at: string; doctor_name: string; organization_name: string }[];
    latest_vitals: {
      systolic_bp: number | null; diastolic_bp: number | null; heart_rate: number | null;
      temperature: string | null; oxygen_saturation: number | null; recorded_at: string;
    } | null;
    latest_consultation: { id: number; created_at: string } | null;
    active_grants: number;
  };
};

function OverviewDetails({ data }: { data: Overview }) {
  const { stats, health, next_appointment: next } = data;
  const vitals = health.latest_vitals;
  const readings = vitals ? [
    ["Blood pressure", vitals.systolic_bp && vitals.diastolic_bp ? `${vitals.systolic_bp}/${vitals.diastolic_bp} mmHg` : null],
    ["Heart rate", vitals.heart_rate == null ? null : `${vitals.heart_rate} bpm`],
    ["Temperature", vitals.temperature == null ? null : `${vitals.temperature} °C`],
    ["Oxygen saturation", vitals.oxygen_saturation == null ? null : `${vitals.oxygen_saturation}%`],
  ].filter(([, value]) => value != null) : [];
  const activity = [
    ...health.recent_documents.map(doc => ({ key: "document" + doc.id, section: "vault", title: "Document uploaded", when: doc.created_at })),
    ...health.recent_prescriptions.map(rx => ({ key: "prescription" + rx.id, section: "prescriptions", title: "Prescription issued", when: rx.created_at })),
    ...(vitals ? [{ key: "vitals", section: "records", title: "Vitals recorded", when: vitals.recorded_at }] : []),
    ...(health.latest_consultation ? [{
      key: "consultation", section: "records", title: "Consultation recorded", when: health.latest_consultation.created_at,
    }] : []),
  ].sort((a, b) => Date.parse(b.when) - Date.parse(a.when)).slice(0, 5);

  return <>
    <section className="patient-stat-grid" aria-label="Appointment and access summary">
      {[
        { label: "Upcoming visits", value: stats.upcoming_appointments, icon: CalendarDays, section: "appointments", query: "?view=upcoming", tone: "sky" },
        { label: "Pending requests", value: stats.pending_appointments, icon: Clock3, section: "appointments", query: "?view=pending", tone: "amber" },
        { label: "Completed visits", value: stats.completed_appointments, icon: CalendarCheck, section: "appointments", query: "?view=completed", tone: "mint" },
        { label: "Active access grants", value: health.active_grants, icon: ShieldCheck, section: "access-control", query: "", tone: "violet" },
      ].map(({ label, value, icon: Icon, section, query, tone }) =>
        <PatientLink section={section} query={query} className="ds-card patient-stat" key={label}>
          <span className="patient-icon" data-tone={tone}><Icon size={21} aria-hidden /></span>
          <span><strong>{value}</strong><span>{label}</span></span><ArrowRight size={16} aria-hidden className="patient-stat-arrow" />
        </PatientLink>)}
    </section>

    <div className="patient-overview-grid">
      <div className="patient-stack">
        <PatientPanel title="Next appointment" icon={CalendarDays} link={{ section: "appointments", label: "All appointments" }}>
          {next ? <div className="patient-next-visit">
            <div className="patient-next-date"><strong>{Number(next.date.slice(8, 10))}</strong>
              <span>{new Intl.DateTimeFormat("en-IN", { month: "short", timeZone: "UTC" }).format(new Date(next.date))}</span>
            </div>
            <div><StatusBadge value={next.status} label={appointmentStatus(next.status)} /><h3>{next.doctor_name}</h3>
              <p>{[next.specialization, next.organization_name].filter(Boolean).join(" · ")}</p>
              <p>{displayDate(next.date)} · {displayTime(next.start_time)}–{displayTime(next.end_time)}</p>
            </div>
            <PatientLink className="ds-button outline" section="appointments" query={`?appointment=${next.id}`}>View details</PatientLink>
          </div> : <EmptyState icon={CalendarDays} title="No upcoming appointments"
            actions={<PatientLink section="doctors" className="ds-button secondary">Find a doctor<ArrowRight size={16} aria-hidden /></PatientLink>}>
            Your next appointment will appear here once you request a visit.
          </EmptyState>}
        </PatientPanel>

        <PatientPanel title="Recent documents" icon={FolderLock} link={{ section: "vault", label: "Open Vault" }}>
          {health.recent_documents.length ? <ul className="patient-summary-list">{health.recent_documents.map(doc =>
            <li key={doc.id}><FileHeart size={18} aria-hidden />
              <PatientLink section="vault" query={`?document=${doc.id}`}><strong>{doc.title}</strong>
                <small>{categoryLabel(doc.category)} · {displayDate(doc.created_at)}</small></PatientLink>
            </li>)}</ul>
            : <EmptyState icon={FileHeart} title="No documents uploaded">Add reports or scans to keep them in your Health Vault.</EmptyState>}
        </PatientPanel>

        <PatientPanel title="Recent prescriptions" icon={Pill} link={{ section: "prescriptions", label: "View prescriptions" }}>
          {health.recent_prescriptions.length ? <ul className="patient-summary-list">{health.recent_prescriptions.map(rx =>
            <li key={rx.id}><Pill size={18} aria-hidden /><PatientLink section="prescriptions" query={`?prescription=${rx.id}`}>
              <strong>{rx.doctor_name}</strong><small>{rx.organization_name} · {displayDate(rx.prescribed_date)}</small>
            </PatientLink></li>)}</ul>
            : <EmptyState icon={Pill} title="No digital prescriptions">Prescriptions issued by your care team will appear here.</EmptyState>}
        </PatientPanel>
      </div>

      <div className="patient-stack">
        <PatientPanel title="Latest vitals" icon={HeartPulse} link={{ section: "records", label: "Medical records" }}>
          {vitals && readings.length ? <><p className="patient-muted">Recorded {displayDate(vitals.recorded_at, true)}</p>
            <dl className="patient-vital-grid">{readings.map(([label, value]) =>
              <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl></>
            : <EmptyState icon={HeartPulse} title="No readings available">Vitals recorded by your care team will appear here.</EmptyState>}
        </PatientPanel>
        <PatientPanel title="Recent activity" icon={Activity}>
          {activity.length ? <ol className="patient-activity">{activity.map(event =>
            <li key={event.key}><PatientLink section={event.section}>{event.title}</PatientLink>
              <time dateTime={event.when}>{displayDate(event.when, true)}</time></li>)}</ol>
            : <EmptyState icon={Activity} title="No activity yet">Uploads, prescriptions, and clinician activity will appear here.</EmptyState>}
        </PatientPanel>
      </div>
    </div>
  </>;
}

export default function PatientOverview({ name }: { name: string }) {
  const query = usePatientResource<Overview>("/patient/overview/?include=health");
  const firstName = name.includes("@") ? "" : name.trim().split(/\s+/)[0];
  return <div className="patient-stack patient-overview">
    <header className="patient-hero">
      <div><p className="patient-eyebrow">Your healthcare hub</p>
        <h1>Welcome{firstName ? `, ${firstName}` : ""}</h1>
        <p>Manage your appointments, health records, and care access in one place.</p>
        <PatientLink section="doctors" className="ds-button primary"><Stethoscope size={19} aria-hidden />Find a doctor<ArrowRight size={16} aria-hidden /></PatientLink>
      </div>
      <div className="patient-hero-art" aria-hidden="true"><HeartPulse size={72} strokeWidth={1.4} /></div>
    </header>
    <PatientResult {...query} label="Loading your health overview…">
      {query.data && <OverviewDetails data={query.data} />}
    </PatientResult>
  </div>;
}
