import type { OrganizationSummary } from "../../app/useAccount";

export type OrganizationWorkspaceProps = {
  organization?: OrganizationSummary;
  organizations: OrganizationSummary[];
  requestedId: number | null;
  section: string;
  name: string;
  email: string;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onLogout: () => void;
};

export type Department = { id: number; name: string; description: string; is_active: boolean };
export type StaffRole = "doctor" | "nurse";
export type StaffMember = {
  id: number;
  name: string;
  email: string;
  phone_number: string;
  qualification: string;
  license_number: string;
  experience_years: number;
  is_verified: boolean;
  is_active: boolean;
  account_active?: boolean;
  specialization?: string;
  consultation_fee?: string;
  bio?: string;
  departments?: { id: number; name: string }[];
};

export const organizationEndpoint = (id: number, path: string) => "/organization/" + id + "/" + path;
