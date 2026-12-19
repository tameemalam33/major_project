import { lazy, Suspense } from "react";
import { LoadingState } from "../../components/ui";
import AdminOverview from "./AdminOverview";
import "./superadmin.css";

const Organizations = lazy(() => import("./Organizations"));
const Accounts = lazy(() => import("./Accounts"));
const ProfessionalVerification = lazy(() => import("./ProfessionalVerification"));
const StoryModeration = lazy(() => import("./StoryModeration"));
const Audit = lazy(() => import("./Audit"));
const Settings = lazy(() => import("./Settings"));

export interface SuperAdminProps {
  name: string;
  email: string;
  accountId: number;
  section: string;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onLogout: () => void;
}

export default function SuperAdminDashboard(props: SuperAdminProps) {
  const { section } = props;
  let content;
  switch (section) {
    case "organizations": content = <Organizations />; break;
    case "users": content = <Accounts accountId={props.accountId} />; break;
    case "verification": content = <ProfessionalVerification />; break;
    case "stories": content = <StoryModeration />; break;
    case "audit": content = <Audit />; break;
    case "settings": content = <Settings {...props} />; break;
    default: content = <AdminOverview />;
  }

  return <div className="superadmin">
    <Suspense fallback={<LoadingState label="Loading this section…" />}>{content}</Suspense>
  </div>;
}
