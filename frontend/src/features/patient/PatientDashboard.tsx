import { lazy } from "react";
import type { Doctor } from "../public/data";
import PatientOverview from "./PatientOverview";
import "./patient.css";

const Directory = lazy(() => import("../public/Directory"));
const PublicProfile = lazy(() => import("../public/PublicProfile"));
const AppointmentHistory = lazy(() => import("../appointments/AppointmentHistory"));
const HealthVault = lazy(() => import("./HealthVault"));
const AccessControl = lazy(() => import("./AccessControl"));
const MedicalRecords = lazy(() => import("./MedicalRecords"));
const Prescriptions = lazy(() => import("./Prescriptions"));
const PatientAccount = lazy(() => import("./PatientAccount"));
const FollowUps = lazy(() => import("./FollowUps"));
const MedicationReminders = lazy(() => import("./MedicationReminders"));
const EmergencyProfile = lazy(() => import("./EmergencyProfile"));
const HealthTrends = lazy(() => import("./HealthTrends"));
const PatientFeedback = lazy(() => import("./PatientFeedback"));

export default function PatientDashboard({ theme, onToggleTheme, onLogout, patientName, email, section,
  profileId, onNameChange, onBookDoctor }: {
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onLogout: () => void;
  patientName: string;
  email: string;
  section: string;
  profileId?: number;
  onNameChange: (name: string) => void;
  onBookDoctor: (doctor: Doctor | number) => void;
}) {
  let content;
  switch (section) {
    case "doctors":
    case "hospitals":
      content = profileId
        ? <PublicProfile key={section + profileId} kind={section} id={profileId} onBookDoctor={onBookDoctor} workspace />
        : <Directory key={section} kind={section} onBookDoctor={onBookDoctor} workspace />;
      break;
    case "appointments": content = <AppointmentHistory />; break;
    case "vault": content = <HealthVault />; break;
    case "access-control": content = <AccessControl />; break;
    case "records": content = <MedicalRecords />; break;
    case "prescriptions": content = <Prescriptions />; break;
    case "follow-ups": content = <FollowUps />; break;
    case "medication-reminders": content = <MedicationReminders />; break;
    case "emergency-profile": content = <EmergencyProfile />; break;
    case "health-trends": content = <HealthTrends />; break;
    case "feedback": content = <PatientFeedback />; break;
    case "profile":
    case "settings":
      content = <PatientAccount key={section} section={section} email={email} theme={theme} onToggleTheme={onToggleTheme}
        onLogout={onLogout} onNameChange={onNameChange} />;
      break;
    default: content = <PatientOverview name={patientName} />;
  }
  return <div className="patient-hub">{content}</div>;
}
