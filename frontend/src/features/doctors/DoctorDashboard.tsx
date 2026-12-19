import { lazy } from "react";
import { Activity, Building2, CalendarCheck, CalendarDays, Clock3, Stethoscope } from "lucide-react";
import { useProtectedResource } from "../../lib/protectedResource";
import { displayTime } from "../patient/patientData";
import { Badge, ClinicalEmpty, ClinicalHeader, ClinicalLink, ClinicalResult, Metrics, Panel } from "../clinical/ClinicalUI";
import { clinicalHref, hasCareEncounter, scopedApi, type AppointmentStatus, type ClinicianWorkspaceProps } from "../clinical/clinicalData";

const Appointments = lazy(() => import("./DoctorAppointments"));
const People = lazy(() => import("./DoctorPeople"));
const Schedule = lazy(() => import("./DoctorSchedule"));
const Account = lazy(() => import("../clinical/ClinicianAccount"));
const DoctorQueue = lazy(() => import("./DoctorQueue"));
const PrescriptionTemplates = lazy(() => import("./PrescriptionTemplates"));

type Overview = {
  doctor: { specialization: string };
  stats: {
    today_appointments: number; pending_appointments: number; upcoming_consultations: number;
    completed_appointments: number; availability_status: boolean;
  };
  today_appointments: { id: number; patient_id: number; patient_name: string; start_time: string; end_time: string; status: AppointmentStatus }[];
  recent_activity: { id: number; kind: string; patient_id: number; appointment_id: number; patient_name: string }[];
};

function DoctorOverview({ organization, name }: { organization: NonNullable<ClinicianWorkspaceProps["organization"]>; name: string }) {
  const query = useProtectedResource<Overview>(scopedApi("/doctor/overview/", organization.id, { include: "activity" }));
  const data = query.data;
  const href = (section: string, params = {}) => clinicalHref("DOCTOR", section, organization.id, params);
  return <div className="clinical-stack">
    <section className="clinical-hero">
      <div><p className="clinical-org"><Building2 size={17} aria-hidden />{organization.name}</p>
        <h1>Welcome, {name}</h1><p>Review your appointments and continue care in your current organization.</p>
        <div className="clinical-actions">
          <ClinicalLink href={href("appointments")}><CalendarDays size={17} aria-hidden />View appointments</ClinicalLink>
          <ClinicalLink href={href("patients")} secondary>Open patients</ClinicalLink>
        </div>
      </div>
      <span className="clinical-hero-mark" aria-hidden="true"><Stethoscope size={72} strokeWidth={1.45} /></span>
    </section>
    <ClinicalResult {...query} label="Loading your organization overview…">
      {data && <>
        <Metrics items={[
          { label: "Appointments today", value: data.stats.today_appointments, icon: CalendarDays },
          { label: "Pending requests", value: data.stats.pending_appointments, icon: Clock3 },
          { label: "Upcoming confirmed", value: data.stats.upcoming_consultations, icon: CalendarCheck },
          { label: "Completed visits", value: data.stats.completed_appointments, icon: Activity },
        ]} />
        <div className="clinical-columns">
          <Panel title="Today’s appointments" icon={CalendarDays} action={<ClinicalLink href={href("appointments", { view: "today" })} secondary>Open appointments</ClinicalLink>}>
            {data.today_appointments.length ? <ul className="clinical-list clinical-history">{data.today_appointments.map(appointment =>
              <li key={appointment.id} className="clinical-titlebar"><div>
                <strong>{appointment.patient_name}</strong>
                <p>{displayTime(appointment.start_time)}–{displayTime(appointment.end_time)}</p>
              </div><Badge status={appointment.status} />
                <ClinicalLink secondary href={hasCareEncounter(appointment.status)
                  ? href("records", { patient: appointment.patient_id, appointment: appointment.id })
                  : href("appointments", { appointment: appointment.id })}>{hasCareEncounter(appointment.status) ? "Open consultation" : "View appointment"}</ClinicalLink>
              </li>)}</ul> : <ClinicalEmpty title="No appointments today" />}
          </Panel>
          <div className="clinical-stack">
            <Panel title="Availability" icon={Clock3} action={<ClinicalLink href={href("availability")} secondary>View schedule</ClinicalLink>}>
              <p>{data.stats.availability_status ? "You have active availability at this organization." : "There is no active availability at this organization."}</p>
            </Panel>
            <Panel title="Recent clinical activity" icon={Activity}>
              {data.recent_activity?.length ? <ul className="clinical-list clinical-history">{data.recent_activity.map(item =>
                <li key={item.kind + item.id} className="clinical-titlebar"><div><strong>{item.patient_name}</strong>
                  <p>{item.kind === "PRESCRIPTION" ? "Prescription issued" : "Consultation note recorded"}</p>
                </div><ClinicalLink secondary href={href("records", { patient: item.patient_id, appointment: item.appointment_id })}>Open consultation</ClinicalLink></li>)}</ul>
                : <ClinicalEmpty title="No recent clinical activity" />}
            </Panel>
          </div>
        </div>
      </>}
    </ClinicalResult>
  </div>;
}

export default function DoctorDashboard(props: ClinicianWorkspaceProps & { onNameChange: (name: string) => void }) {
  const { section, organization, requestedId } = props;
  let content;
  if (section === "profile" || section === "settings") content = <Account role="DOCTOR" props={props} onNameChange={props.onNameChange} />;
  else if (section === "templates") content = <PrescriptionTemplates />;
  else if (!organization) content = <><ClinicalHeader title="Organization access unavailable" />
    <ClinicalEmpty title="An approved doctor membership is required to open clinical work." />
    {requestedId !== null && props.organizations.length > 0 && <div><ClinicalLink href={clinicalHref("DOCTOR", section)}>Open my organization</ClinicalLink></div>}</>;
  else if (section === "appointments") content = <Appointments organizationId={organization.id} />;
  else if (section === "patients" || section === "records") content = <People key={section} organization={organization} section={section} />;
  else if (section === "availability") content = <Schedule organization={organization} />;
  else if (section === "queue") content = <DoctorQueue organization={organization} />;
  else content = <DoctorOverview organization={organization} name={props.name} />;

  return <div className="clinical clinical-stack">{content}</div>;
}
