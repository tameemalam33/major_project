export const workspaces = {
  PATIENT: {
    segment: "patient", label: "Personal Healthcare Hub", sections: {
      overview: "Overview", doctors: "Find Doctors", hospitals: "Hospitals",
      appointments: "Appointments", vault: "Health Vault", records: "Medical records",
      prescriptions: "Prescriptions", "medication-reminders": "Medication reminders", "follow-ups": "Follow-ups",
      "health-trends": "Health trends", notifications: "Notifications", feedback: "Feedback and complaints",
      "access-control": "Access Control", "emergency-profile": "Emergency profile", profile: "My profile", settings: "Settings",
    },
  },
  DOCTOR: {
    segment: "doctor", label: "Doctor workspace", sections: {
      overview: "Overview", appointments: "Appointments", patients: "Patients", records: "Consultations",
      queue: "Clinical queue", availability: "Schedule", templates: "Prescription templates",
      "staff-roster": "Staff roster", announcements: "Announcements", notifications: "Notifications", profile: "Professional Profile", settings: "Settings",
    },
  },
  NURSE: {
    segment: "nurse", label: "Nurse workspace", sections: {
      overview: "Overview", assignments: "My Tasks", "patient-care": "Assigned Patients",
      "staff-roster": "Staff roster", announcements: "Announcements", notifications: "Notifications", profile: "Profile", settings: "Settings",
    },
  },
  RECEPTIONIST: {
    segment: "receptionist", label: "Reception workspace", sections: {
      overview: "Overview", appointments: "Appointments", "check-in": "Patient check-in",
      "staff-roster": "Staff availability", announcements: "Announcements", settings: "Settings",
    },
  },
  ORGANIZATION_ADMIN: {
    segment: "organization", label: "Organization operations", sections: {
      overview: "Overview", staff: "Staff", departments: "Departments",
      appointments: "Appointments", availability: "Availability", "staff-roster": "Staff roster",
      announcements: "Announcements", analytics: "Operational analytics", complaints: "Complaints",
      profile: "Hospital profile", stories: "Healthcare stories", settings: "Settings",
    },
  },
  SUPER_ADMIN: {
    segment: "admin", label: "Platform administration", sections: {
      overview: "Overview", organizations: "Organizations", users: "Users",
      verification: "Professional verification", stories: "Story moderation", audit: "Security and audit",
      settings: "Settings",
    },
  },
} as const;

export const patientNavigation = [
  ["Workspace", ["overview", "doctors", "hospitals", "appointments", "notifications", "feedback"]],
  ["My Health", ["vault", "records", "prescriptions", "medication-reminders", "follow-ups", "health-trends"]],
  ["Privacy and Safety", ["access-control", "emergency-profile"]],
  ["Account", ["profile", "settings"]],
] as const satisfies ReadonlyArray<readonly [string, ReadonlyArray<keyof typeof workspaces.PATIENT.sections>]>;

export type Role = keyof typeof workspaces;
export function hasOrganizationContext(role: Role) {
  return role === "ORGANIZATION_ADMIN" || role === "DOCTOR" || role === "NURSE" || role === "RECEPTIONIST";
}

const workspaceAliases: Partial<Record<Role, Record<string, string>>> = {
  DOCTOR: { prescriptions: "records", consultations: "records", schedule: "availability" },
  NURSE: { notes: "assignments", schedule: "assignments" },
  ORGANIZATION_ADMIN: { doctors: "staff", nurses: "staff" },
};
export type Route =
  | { page: "home" | "sign-in" | "missing" | "organization-apply" | "staff-invitation" }
  | { page: "directory"; kind: "doctors" | "hospitals" | "stories" }
  | { page: "public-profile"; kind: "doctors" | "hospitals" | "stories"; id: number }
  | { page: "book"; doctorId: number }
  | { page: "workspace"; role: Role; section: string; organizationId: number | null; profileId?: number };

export function isRole(value: unknown): value is Role {
  return typeof value === "string" && Object.hasOwn(workspaces, value);
}

function validId(value: string | null): number | null {
  if (!value || !/^[1-9]\d*$/.test(value)) return null;
  const id = Number(value);
  return Number.isSafeInteger(id) ? id : null;
}

export function readRoute(path: string): Route {
  const url = new URL(path, "https://mediqo.invalid");
  const pathname = url.pathname.replace(/\/+$/, "") || "/";
  if (pathname === "/") return { page: "home" };
  if (pathname === "/sign-in") return { page: "sign-in" };
  if (pathname === "/organizations/apply") return { page: "organization-apply" };
  if (pathname === "/staff-invitation") return { page: "staff-invitation" };

  const publicPath = /^\/(doctors|hospitals|stories)(?:\/([^/]+))?$/.exec(pathname);
  if (publicPath) {
    const kind = publicPath[1] as "doctors" | "hospitals" | "stories";
    if (!publicPath[2]) return { page: "directory", kind };
    const id = validId(publicPath[2]);
    return id ? { page: "public-profile", kind, id } : { page: "missing" };
  }

  const book = /^\/book\/([^/]+)$/.exec(pathname);
  const doctorId = validId(book?.[1] ?? null);
  if (doctorId) return { page: "book", doctorId };

  const patientProfile = /^\/workspace\/patient\/(doctors|hospitals)\/([^/]+)$/.exec(pathname);
  const profileId = validId(patientProfile?.[2] ?? null);
  if (patientProfile && profileId && !url.searchParams.has("organization")) {
    return { page: "workspace", role: "PATIENT", section: patientProfile[1], organizationId: null, profileId };
  }

  const workspace = /^\/workspace\/([^/]+)(?:\/([^/]+))?$/.exec(pathname);
  if (workspace) {
    const role = (Object.keys(workspaces) as Role[]).find(key => workspaces[key].segment === workspace[1]);
    const requested = workspace[2] ?? "overview";
    const aliases = role && workspaceAliases[role];
    const section = aliases && Object.hasOwn(aliases, requested) ? aliases[requested] : requested;
    const rawOrganization = url.searchParams.get("organization");
    const organizationId = validId(rawOrganization);
    if (role && Object.hasOwn(workspaces[role].sections, section) &&
        (rawOrganization === null || (hasOrganizationContext(role) && organizationId !== null))) {
      return { page: "workspace", role, section, organizationId };
    }
  }
  return { page: "missing" };
}

export function isRecoveryLocation(path: string) {
  const url = new URL(path, "https://mediqo.invalid");
  const fragment = new URLSearchParams(url.hash.slice(1));
  return (fragment.get("type") === "recovery" && fragment.has("access_token"))
    || (url.searchParams.get("type") === "recovery" && url.searchParams.has("code"))
    || (url.pathname === "/sign-in" && url.searchParams.get("mode") === "reset");
}

export function workspacePath(role: Role, section = "overview", organizationId?: number) {
  const query = hasOrganizationContext(role) && organizationId ? `?organization=${organizationId}` : "";
  return `/workspace/${workspaces[role].segment}/${section}${query}`;
}
