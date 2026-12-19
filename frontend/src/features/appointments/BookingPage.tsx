import { useRef, useState, type FormEvent } from "react";
import { ArrowLeft, Building2, CalendarDays, CheckCircle2, Clock3, Stethoscope, UserRound } from "lucide-react";
import { useLocation } from "../../app/navigation";
import { ProtectedRequestError } from "../../lib/protectedResource";
import { Button } from "../../components/ui";
import type { Doctor } from "../../LandingPage";
import { Feedback, PatientHeader, PatientPanel } from "../patient/PatientUI";
import { displayDate, displayTime } from "../patient/patientData";
import { patientRequest, useActionSignal } from "../patient/patientRequest";
import AppointmentSlots from "./AppointmentSlots";
import { scheduleClock, scheduleZoneLabel, validScheduleDate, type AppointmentSlot } from "./scheduleData";
import "../patient/patient.css";
import "./BookingPage.css";

export default function BookingPage({ doctor, onBack, onBookingSuccess }: {
  doctor: Doctor; onBack: () => void; onBookingSuccess: () => void;
}) {
  const organizations = doctor.organizations ?? [];
  const location = useLocation();
  const query = new URL(location, "https://mediqo.invalid").searchParams;
  const preferred = organizations.find(org => String(org.id) === query.get("organization")) ??
    (organizations.length === 1 ? organizations[0] : undefined);
  const [organizationId, setOrganizationId] = useState(preferred ? String(preferred.id) : "");
  const [date, setDate] = useState(() => {
    const proposed = query.get("date") ?? "";
    return validScheduleDate(proposed) && proposed >= scheduleClock(preferred?.timezone).date ? proposed : "";
  });
  const [choice, setChoice] = useState<{ slot: AppointmentSlot; timezone?: string }>();
  const [visitType, setVisitType] = useState<"HOSPITAL" | "HOME">("HOSPITAL");
  const [availabilityVersion, setAvailabilityVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);
  const actionSignal = useActionSignal();
  const inFlight = useRef(false);
  const organization = organizations.find(org => String(org.id) === organizationId);
  const slot = choice?.slot;
  const today = scheduleClock(organization?.timezone).date;
  const dateValid = validScheduleDate(date) && date >= today;

  async function submit(event: FormEvent<HTMLFormElement>) {
    const signal = actionSignal();
    event.preventDefault();
    if (!signal || inFlight.current || success) return;
    const values = new FormData(event.currentTarget);
    const inputs = Object.fromEntries(Array.from(values, ([key, value]) => [key, String(value).trim()]));
    if (!organization || !dateValid || !slot?.is_available) {
      setError("Choose a facility, an appointment date, and an available time."); return;
    }
    if (!inputs.patient_name || !inputs.patient_phone || !inputs.reason_for_visit) {
      setError("Enter the patient name, phone number and reason for the visit."); return;
    }
    if (visitType === "HOME" && !inputs.home_address) {
      setError("Enter the address for the home visit."); return;
    }
    inFlight.current = true; setBusy(true); setError("");
    try {
      const result = await patientRequest<{ appointment?: { id: number; status: string } }>("/appointments/book/", {
        method: "POST", signal, body: JSON.stringify({
          doctor_id: doctor.id, organization_id: organization.id, appointment_date: date, start_time: slot.start_time,
          scheduled_start: slot.scheduled_start,
          visit_type: visitType, home_address: inputs.home_address, patient_name: inputs.patient_name, patient_age: Number(inputs.patient_age),
          patient_gender: inputs.patient_gender, patient_phone: inputs.patient_phone,
          reason_for_visit: inputs.reason_for_visit, existing_conditions: inputs.existing_conditions,
        }),
      });
      if (!result.appointment?.id || result.appointment.status !== "PENDING") {
        throw new Error("The request could not be confirmed. Check Appointments before retrying.");
      }
      setSuccess(true);
    } catch (failure) {
      if (signal.aborted) return;
      if (failure instanceof ProtectedRequestError && failure.status === 409) {
        setChoice(undefined);
        setAvailabilityVersion(previous => previous + 1);
        setError(`That time is no longer available. ${failure.message} Choose another time from the refreshed list.`);
      } else {
        setError(failure instanceof Error ? failure.message : "The request could not be confirmed. Check Appointments before retrying.");
      }
    } finally {
      inFlight.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }

  if (success) return <div className="patient-hub patient-stack">
    <PatientHeader title="Appointment requested" />
    <PatientPanel title="Pending doctor approval" icon={CheckCircle2}>
      <p>Your {visitType === "HOME" ? "home visit" : "appointment"} request with {doctor.name} through {organization?.name} was submitted for {displayDate(date)} at {slot && displayTime(slot.start_time)} ({scheduleZoneLabel(choice?.timezone)}).</p>
      <div className="patient-actions"><Button onClick={onBookingSuccess}>View appointments</Button></div>
    </PatientPanel>
  </div>;

  return <div className="patient-hub patient-stack">
    <div><Button className="patient-back" variant="ghost" onClick={onBack}><ArrowLeft size={18} aria-hidden />Back to doctors</Button></div>
    <PatientHeader title="Book an appointment" description="Choose a hospital or clinic and request an available appointment time." />
    {!organizations.length ? <p className="patient-alert" role="status">This doctor has no approved hospital or clinic available for booking.</p>
      : <form className="patient-booking" onSubmit={submit}>
        <div className="patient-stack">
          <PatientPanel title="Facility and time" icon={CalendarDays}>
            <div className="patient-form-grid patient-form">
              <label>Hospital or clinic<select className="ds-control" value={organizationId} required disabled={busy}
                onChange={event => {
                  const facility = organizations.find(org => String(org.id) === event.target.value);
                  setOrganizationId(event.target.value);
                  if (date < scheduleClock(facility?.timezone).date) setDate("");
                  setChoice(undefined); setError("");
                }}>
                <option value="">Choose a facility</option>
                {organizations.map(org => <option key={org.id} value={org.id}>{[org.name, org.city].filter(Boolean).join(" · ")}</option>)}
              </select></label>
              <label>Appointment date<input className="ds-control" type="date" value={date} min={today} required disabled={busy}
                onChange={event => { setDate(event.target.value); setChoice(undefined); setError(""); }} /></label>
            </div>
            {organization && dateValid && <AppointmentSlots key={`${organizationId}/${date}/${availabilityVersion}`}
              doctorId={doctor.id} organizationId={organization.id} date={date} timezone={organization.timezone} selected={slot} disabled={busy}
              onSelect={(value, timezone) => { setChoice({ slot: value, timezone }); setError(""); }} />}
          </PatientPanel>
          <PatientPanel title="Patient details" icon={UserRound}>
            <fieldset className="patient-form-grid patient-form booking-fields" disabled={busy}>
              <label>Patient name<input className="ds-control" name="patient_name" autoComplete="name" maxLength={150} required /></label>
              <label>Age<input className="ds-control" name="patient_age" type="number" min="0" max="120" step="1" required /></label>
              <label>Gender<select className="ds-control" name="patient_gender" required defaultValue="">
                <option value="" disabled>Select gender</option><option value="MALE">Male</option>
                <option value="FEMALE">Female</option><option value="OTHER">Other</option></select></label>
              <label>Phone number<input className="ds-control" name="patient_phone" type="tel" autoComplete="tel" maxLength={20} required /></label>
              <label>Visit type<select className="ds-control" value={visitType}
                onChange={event => setVisitType(event.target.value === "HOME" ? "HOME" : "HOSPITAL")}>
                <option value="HOSPITAL">Facility visit</option><option value="HOME">Home visit</option>
              </select></label>
              {visitType === "HOME" && <label className="booking-wide">Home visit address<textarea className="ds-control" name="home_address" rows={2} required /></label>}
              <label className="booking-wide">Reason for visit<textarea className="ds-control" name="reason_for_visit" rows={3} required /></label>
              <label className="booking-wide">Existing conditions (optional)<textarea className="ds-control" name="existing_conditions" rows={2} /></label>
            </fieldset>
          </PatientPanel>
        </div>
        <div className="patient-stack booking-summary">
          <PatientPanel title="Appointment summary" icon={Stethoscope}>
            <h3>{doctor.name}</h3><p>{[doctor.specialization, doctor.qualification].filter(Boolean).join(" · ")}</p>
            <ul className="booking-summary-items">
              {organization && <li><Building2 size={18} aria-hidden />{organization.name}</li>}
              {dateValid && <li><CalendarDays size={18} aria-hidden />{displayDate(date)}</li>}
              {slot && <li><Clock3 size={18} aria-hidden />{displayTime(slot.start_time)}–{displayTime(slot.end_time)} · {scheduleZoneLabel(choice?.timezone)}</li>}
            </ul>
            {String(doctor.consultation_fee).trim() && <p className="booking-summary-fee"><span>Consultation fee</span><strong>₹{doctor.consultation_fee}</strong></p>}
            <p className="patient-muted">The doctor will review your request after you submit it.</p>
            <Feedback error={error} />
            <Button className="booking-submit" type="submit" busy={busy}>{busy ? "Submitting request…" : "Request appointment"}</Button>
          </PatientPanel>
        </div>
      </form>}
  </div>;
}
