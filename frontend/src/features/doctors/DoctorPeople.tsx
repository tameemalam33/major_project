import { lazy, useState } from "react";
import { ClipboardList, UsersRound } from "lucide-react";
import { followLink, navigate, useLocation } from "../../app/navigation";
import type { OrganizationSummary } from "../../app/useAccount";
import { useProtectedResource } from "../../lib/protectedResource";
import { displayDate, displayTime } from "../patient/patientData";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Panel } from "../clinical/ClinicalUI";
import { clinicalHref, idFromQuery, scopedApi, type AppointmentStatus } from "../clinical/clinicalData";

const DoctorChart = lazy(() => import("./DoctorChart"));
const DoctorVault = lazy(() => import("./DoctorVault"));
const ConnectedEncounter = lazy(() => import("./ConnectedEncounter"));

export type Encounter = {
  id: number; date: string; time: string; status: AppointmentStatus; reason: string;
  organization_id: number; organization_name: string;
};
export type CarePatient = {
  patient_id: number; name: string; age: number; gender: string; phone: string; last_visit_date: string;
  appointments: Encounter[];
};

export default function DoctorPeople({ organization, section }: { organization: OrganizationSummary; section: string }) {
  const location = useLocation();
  const params = new URL(location, window.location.origin).searchParams;
  const requested = params.get("patient");
  const patientId = idFromQuery(requested);
  const appointmentId = idFromQuery(params.get("appointment"));
  const showVault = params.get("view") === "vault";
  const resource = useProtectedResource<{ patients: CarePatient[] }>(scopedApi("/doctor/patients/", organization.id));
  const [search, setSearch] = useState("");
  const patients = resource.data?.patients ?? [];
  const selected = patients.find(patient => patient.patient_id === patientId);
  const encounter = selected?.appointments.find(item => item.id === appointmentId && item.organization_id === organization.id);
  const visible = patients.filter(patient => patient.name.toLowerCase().includes(search.trim().toLowerCase()));

  function href(filters: Record<string, string | number> = {}) {
    return clinicalHref("DOCTOR", section, organization.id, filters);
  }

  return <div className="clinical-stack">
    <ClinicalHeader title={selected?.name ?? (section === "records" ? "Consultations" : "Patients")}
      description={selected ? organization.name : section === "records"
        ? "Choose a patient to review the chart and work on an authorized encounter."
        : "Patients with a confirmed or completed encounter at this organization."}
      actions={selected && <ClinicalLink href={href()} secondary>Back to {section === "records" ? "consultations" : "patients"}</ClinicalLink>} />
    <ClinicalResult {...resource} label="Loading authorized patients…">
      {requested !== null ? selected ? <>
        <Panel title="Care context" icon={ClipboardList}>
          <label>Appointment<select className="ds-control" aria-label="Select care appointment" value={appointmentId ?? ""}
            onChange={event => navigate(href({ patient: selected.patient_id, ...(event.target.value ? { appointment: event.target.value } : {}),
              ...(showVault ? { view: "vault" } : {}) }))}>
            <option value="">Patient history at this organization</option>
              {selected.appointments.filter(item => item.organization_id === organization.id).map(appointment =>
                <option value={appointment.id} key={appointment.id}>{displayDate(appointment.date)} at {displayTime(appointment.time)}</option>)}
          </select></label>
          {appointmentId && !encounter &&
            <p className="clinical-error" role="alert">This encounter is unavailable for the selected patient.</p>}
        </Panel>
        <nav className="clinical-tabs" aria-label="Patient details">
          <ContextLink href={href({ patient: selected.patient_id, ...(appointmentId ? { appointment: appointmentId } : {}) })}
            active={!showVault}>Clinical chart</ContextLink>
          <ContextLink href={href({ patient: selected.patient_id, ...(appointmentId ? { appointment: appointmentId } : {}), view: "vault" })}
            active={showVault}>Health Vault</ContextLink>
        </nav>
        {showVault
          ? <DoctorVault key={selected.patient_id} patient={selected} organization={organization} />
          : encounter ? <ConnectedEncounter key={`${organization.id}:${encounter.id}`}
              patient={selected} organization={organization} appointment={encounter} />
            : <DoctorChart key={selected.patient_id} patient={selected} organization={organization} />}
      </> : <p className="clinical-error" role="alert">This patient is unavailable in the selected organization.</p>
        : <Panel title="Authorized patients" icon={UsersRound}>
          <label>Search by patient<input type="search" className="ds-control" value={search} onChange={event => setSearch(event.target.value)} /></label>
          {visible.length ? <ul className="clinical-list clinical-cards clinical-form">{visible.map(patient =>
            <li className="ds-card clinical-item" key={patient.patient_id}>
              <div className="clinical-titlebar"><h3>{patient.name}</h3>{patient.appointments[0] && <Badge status={patient.appointments[0].status} />}</div>
              <p>{patient.appointments.length} {patient.appointments.length === 1 ? "encounter" : "encounters"} · Latest {displayDate(patient.last_visit_date)}</p>
              <div className="clinical-actions"><ClinicalLink secondary href={href({ patient: patient.patient_id })}>
                {section === "records" ? "Open consultation" : "Open chart"}</ClinicalLink></div>
            </li>)}</ul> : <ClinicalEmpty title={search ? "No patients match this search" : "No authorized patients at this organization"} />}
        </Panel>}
    </ClinicalResult>
  </div>;
}

function ContextLink({ href, active, children }: { href: string; active: boolean; children: string }) {
  return <a href={href} className="ds-button ghost" aria-current={active ? "page" : undefined}
    onClick={event => followLink(event)}>{children}</a>;
}
