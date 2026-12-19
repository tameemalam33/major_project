import { useRef, useState, type FormEvent } from "react";
import { Building2 } from "lucide-react";
import { API_URL } from "../../lib/api";
import { Button } from "../../components/ui";
import { PublicLink } from "./PublicLayout";

const organizationFields = [
  ["organization_name", "Organization name", "text", 200],
  ["registration_number", "Registration number", "text", 100],
  ["organization_email", "Organization email", "email", 254],
  ["organization_phone", "Organization phone", "tel", 20],
  ["city", "City", "text", 100],
  ["state", "State", "text", 100],
  ["postal_code", "Postal code", "text", 20],
] as const;

const contactFields = [
  ["admin_full_name", "Contact name", "text", 150],
  ["admin_email", "Contact email", "email", 254],
  ["admin_phone", "Contact phone", "tel", 20],
] as const;

export default function OrganizationApplication() {
  const request = useRef(false);
  const [pending, setPending] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");

  async function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current || confirmed) return;
    const form = new FormData(event.currentTarget);
    const allowed = [...organizationFields.map(field => field[0]), ...contactFields.map(field => field[0]), "organization_type", "address_line"];
    const payload = Object.fromEntries(allowed.map(key => [key, String(form.get(key) ?? "").trim()]));
    if (Object.values(payload).some(value => !value)) {
      setError("Complete all required fields before submitting.");
      return;
    }
    setError("");
    setPending(true);
    request.current = true;
    try {
      const response = await fetch(API_URL + "/organization/register/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "omit",
        body: JSON.stringify(payload),
      });
      const result = await response.json().catch(() => null);
      if (response.status !== 201) throw new Error(result?.error || "The application could not be submitted. Please try again.");
      setConfirmed(true);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to submit the application.");
    } finally {
      request.current = false;
      setPending(false);
    }
  }

  return <>
    <section className="public-intro"><div className="public-container">
      <nav className="public-breadcrumb" aria-label="Breadcrumb"><PublicLink href="/">Home</PublicLink><span aria-hidden="true">/</span><span aria-current="page">Organization application</span></nav>
      <h1>Apply to join Mediqo</h1><p>Tell us about your hospital or clinic and who will coordinate the application.</p>
    </div></section>
    <section className="public-container public-section application-layout" aria-label="Organization application">
      <aside className="application-side ds-card"><span className="public-icon"><Building2 size={24} aria-hidden="true" /></span>
        <h2>What happens next</h2>
        <ol><li>Submit your organization and contact details.</li><li>The Mediqo team reviews your application.</li><li>Approved organizations can be invited to activate their workspace.</li></ol>
        <p>Submitting an application only starts the review. It does not grant access to an organization workspace.</p>
      </aside>
      {confirmed ? <section className="public-status ds-card">
        <h2>Application received</h2><p role="status">Your organization application is pending review.</p>
        <PublicLink href="/" className="public-text-link">Return to Mediqo</PublicLink>
      </section> : <form className="ds-card application-form" onSubmit={apply}>
        <fieldset disabled={pending}>
          <legend>Organization details</legend>
          <div className="application-fields">
            <label>Facility type<select name="organization_type" className="ds-control" required defaultValue="">
              <option value="" disabled>Select a facility type</option><option value="HOSPITAL">Hospital</option><option value="CLINIC">Clinic</option>
            </select></label>
            {organizationFields.map(([key, label, type, max]) => <label key={key}>{label}
              <input name={key} className="ds-control" type={type} maxLength={max} required />
            </label>)}
            <label>Street address<textarea name="address_line" className="ds-control" rows={2}
              autoComplete="street-address" maxLength={255} required /></label>
          </div>
        </fieldset>
        <fieldset disabled={pending}>
          <legend>Application contact</legend>
          <div className="application-fields">{contactFields.map(([key, label, type, max]) => <label key={key}>{label}
            <input name={key} className="ds-control" type={type} maxLength={max} required />
          </label>)}</div>
        </fieldset>
        {error && <p className="public-form-error" role="alert">{error}</p>}
        <Button type="submit" busy={pending}>{pending ? "Submitting application…" : "Submit for review"}</Button>
      </form>}
    </section>
  </>;
}
