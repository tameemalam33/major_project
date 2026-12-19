export const defaultScheduleZone = "UTC";

export type AppointmentSlot = {
  start_time: string;
  end_time: string;
  status: string;
  is_available: boolean;
  scheduled_start?: string;
  scheduled_end?: string;
};

const daysInWeek = 7;
const clocks = new Map<string, Intl.DateTimeFormat>();

export function scheduleClock(zone = defaultScheduleZone, now = new Date()) {
  let formatter = clocks.get(zone);
  if (!formatter) {
    const options: Intl.DateTimeFormatOptions = {
      timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    };
    try { formatter = new Intl.DateTimeFormat("en-CA", options); }
    catch { formatter = new Intl.DateTimeFormat("en-CA", { ...options, timeZone: defaultScheduleZone }); }
    clocks.set(zone, formatter);
  }
  const parts = Object.fromEntries(formatter.formatToParts(now).map(part => [part.type, part.value]));
  return { date: `${parts.year}-${parts.month}-${parts.day}`, time: `${parts.hour}:${parts.minute}` };
}

export function scheduleZoneLabel(zone?: string) {
  return (zone || defaultScheduleZone).replaceAll("_", " ");
}

export function validScheduleDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().startsWith(value + "T");
}

export function shiftScheduleDate(value: string, days: number) {
  const date = new Date(value + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

export function calendarDates(selected: string, range: "day" | "week") {
  if (range === "day") return [selected];
  const date = new Date(selected + "T00:00:00Z");
  const monday = shiftScheduleDate(selected, -((date.getUTCDay() + 6) % daysInWeek));
  return Array.from({ length: daysInWeek }, (_, index) => shiftScheduleDate(monday, index));
}

export function isFutureVisit(item: {
  appointment_date: string;
  start_time: string;
  status: string;
  timezone?: string;
  scheduled_start?: string | null;
}, now = new Date()) {
  if (item.status !== "PENDING" && item.status !== "CONFIRMED") return false;
  const instant = Date.parse(item.scheduled_start ?? "");
  if (Number.isFinite(instant)) return instant > now.getTime();
  const local = scheduleClock(item.timezone, now);
  return item.appointment_date > local.date ||
    (item.appointment_date === local.date && item.start_time.slice(0, 5) > local.time);
}

export type TimeWindow = { start_time: string; end_time: string };
const wallMinutes = (time: string) => {
  const [hours, minutes] = time.split(":").map(Number);
  return hours * 60 + minutes;
};

export function validateWorkingHours(hours: TimeWindow, duration: number, breaks: TimeWindow[] = []) {
  const validTime = (time: string) => /^([01]\d|2[0-3]):[0-5]\d$/.test(time);
  if (!validTime(hours.start_time) || !validTime(hours.end_time) || hours.end_time <= hours.start_time) {
    return "End time must be later than start time.";
  }
  if (!Number.isInteger(duration) || duration < 5 || duration > 240 ||
      duration > wallMinutes(hours.end_time) - wallMinutes(hours.start_time)) {
    return "Choose a visit length from 5 to 240 minutes that fits these hours.";
  }
  const ordered = [...breaks].sort((left, right) => left.start_time.localeCompare(right.start_time));
  for (const [index, entry] of ordered.entries()) {
    if (!validTime(entry.start_time) || !validTime(entry.end_time) || entry.end_time <= entry.start_time ||
        entry.start_time < hours.start_time || entry.end_time > hours.end_time) {
      return "Each break must have a start and end time within these working hours.";
    }
    if (index && ordered[index - 1].end_time > entry.start_time) return "Break times cannot overlap.";
  }
  return "";
}
