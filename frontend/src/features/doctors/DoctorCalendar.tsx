import { useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "../../components/ui";
import { useProtectedResource } from "../../lib/protectedResource";
import { calendarDates, scheduleClock, scheduleZoneLabel, shiftScheduleDate, validScheduleDate } from "../appointments/scheduleData";
import { Badge, ClinicalResult, Panel } from "../clinical/ClinicalUI";
import { clinicalHref, scopedApi, type Appointment } from "../clinical/clinicalData";
import { followLink } from "../../app/navigation";
import { displayDate, displayTime } from "../patient/patientData";

const dayHeading = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

export default function DoctorCalendar({ organizationId, timezone }: { organizationId: number; timezone?: string }) {
  const [range, setRange] = useState<"day" | "week">("week");
  const [chosen, setChosen] = useState("");
  const resource = useProtectedResource<{ appointments: (Appointment & { timezone?: string })[]; timezone: string }>(
    scopedApi("/doctor/calendar/", organizationId, { range, ...(chosen ? { date: chosen } : {}) }),
  );
  const zone = resource.data?.timezone ?? timezone;
  const today = scheduleClock(zone).date;
  const date = chosen || today;
  const dates = calendarDates(date, range);
  const appointments = resource.data?.appointments ?? [];
  const offset = range === "week" ? 7 : 1;

  return <Panel title="Appointment calendar" icon={CalendarDays}>
    <div className="clinical-stack">
      <div className="schedule-toolbar">
        <div className="clinical-actions" role="group" aria-label="Calendar view">
          <Button variant={range === "day" ? "secondary" : "outline"} aria-pressed={range === "day"} onClick={() => setRange("day")}>Day</Button>
          <Button variant={range === "week" ? "secondary" : "outline"} aria-pressed={range === "week"} onClick={() => setRange("week")}>Week</Button>
        </div>
        <label>Calendar date<input className="ds-control" type="date" value={date}
          onChange={event => { if (validScheduleDate(event.target.value)) setChosen(event.target.value); }} /></label>
        <div className="clinical-actions" role="group" aria-label="Calendar navigation">
          <Button icon variant="outline" aria-label={`Previous ${range}`} onClick={() => setChosen(shiftScheduleDate(date, -offset))}><ChevronLeft size={19} aria-hidden /></Button>
          <Button variant="outline" onClick={() => setChosen("")}>Today</Button>
          <Button icon variant="outline" aria-label={`Next ${range}`} onClick={() => setChosen(shiftScheduleDate(date, offset))}><ChevronRight size={19} aria-hidden /></Button>
        </div>
      </div>
      <p className="clinical-muted" role="status">
        {displayDate(dates[0])}{range === "week" && ` – ${displayDate(dates[dates.length - 1])}`} · {scheduleZoneLabel(zone)}
      </p>
      <ClinicalResult {...resource} label="Loading calendar…">
        <ul className="clinical-list schedule-calendar" data-range={range}>
          {dates.map(day => {
            const visits = appointments.filter(appointment => appointment.appointment_date === day);
            return <li key={day} className="schedule-calendar-day" aria-current={day === today ? "date" : undefined}>
              <h3><time dateTime={day}>{dayHeading.format(new Date(day + "T00:00:00Z"))}</time></h3>
              {visits.length > 0 ? <ul className="clinical-list">{visits.map(appointment => <li key={appointment.id}>
                <a className="schedule-visit" href={clinicalHref("DOCTOR", "appointments", organizationId, { appointment: appointment.id })}
                  onClick={event => followLink(event)}>
                  <strong>{appointment.patient.name}</strong>
                  <span>{displayTime(appointment.start_time)}–{displayTime(appointment.end_time)}</span>
                  {appointment.timezone && appointment.timezone !== zone && <span>{scheduleZoneLabel(appointment.timezone)}</span>}
                  <Badge status={appointment.status} />
                </a>
              </li>)}</ul> : <p className="clinical-muted">No appointments</p>}
            </li>;
          })}
        </ul>
      </ClinicalResult>
    </div>
  </Panel>;
}
