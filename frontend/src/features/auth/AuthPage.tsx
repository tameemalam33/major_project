import { useRef, useState, type FormEvent } from "react";
import { Eye, EyeOff, ShieldCheck } from "lucide-react";
import { navigate, useLocation } from "../../app/navigation";
import { Button } from "../../components/ui";
import { loginWithEmail, registerWithEmail, resetPassword, updatePassword } from "../../lib/auth";
import { Brand, PublicLink } from "../public/PublicLayout";

type Mode = "signin" | "signup" | "recover" | "reset";

function Password({ label, name, autoComplete }: {
  label: string;
  name: string;
  autoComplete: "current-password" | "new-password";
}) {
  const [visible, setVisible] = useState(false);
  return <div className="password-field">
    <label htmlFor={name}>{label}</label>
    <div className="password-control">
      <input id={name} className="ds-control" name={name} type={visible ? "text" : "password"}
        autoComplete={autoComplete} minLength={6} required />
      <Button variant="outline" icon aria-label={(visible ? "Hide " : "Show ") + label.toLowerCase()}
        aria-pressed={visible} onClick={() => setVisible(!visible)}>
        {visible ? <EyeOff size={19} aria-hidden="true" /> : <Eye size={19} aria-hidden="true" />}
      </Button>
    </div>
  </div>;
}

const text = {
  signin: ["Sign in", "Continue to your Mediqo workspace.", "Sign in", "Signing in…"],
  signup: ["Create a patient account", "Book appointments and manage your documents in Health Vault.", "Create account", "Creating account…"],
  recover: ["Reset your password", "Enter your account email to request a reset link.", "Send reset link", "Sending reset link…"],
  reset: ["Choose a new password", "Enter a new password for your Mediqo account.", "Update password", "Updating password…"],
} as const;

export default function AuthPage({ theme = "light", recovering = false, recoveryRequired, passwordUpdated, onCancelRecovery, onPasswordUpdated }: {
  theme?: "light" | "dark";
  recovering?: boolean;
  recoveryRequired: boolean;
  passwordUpdated: boolean;
  onCancelRecovery: () => void;
  onPasswordUpdated: () => Promise<void>;
}) {
  const location = useLocation();
  const url = new URL(location, window.location.origin);
  const requested = url.searchParams.get("mode");
  const mode: Mode = recoveryRequired ? "reset" : requested && Object.hasOwn(text, requested) ? requested as Mode : "signin";
  const [title, description, submitLabel, busyLabel] = text[mode];
  const validRecovery = mode !== "reset" || recovering;
  const signInHref = url.pathname === "/" ? "/sign-in" : url.pathname;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const submitting = useRef(false);
  const emailRef = useRef<HTMLInputElement>(null);

  function switchMode(next: Mode) {
    setError("");
    setMessage("");
    navigate(signInHref + (next === "signin" ? "" : "?mode=" + next));
    requestAnimationFrame(() => emailRef.current?.focus());
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current || !validRecovery) return;
    const fields = new FormData(event.currentTarget);
    const email = String(fields.get("email") ?? "").trim();
    const password = String(fields.get("password") ?? "");
    const phone = String(fields.get("phone") ?? "").trim();
    const fullName = String(fields.get("name") ?? "").trim();
    setError("");
    setMessage("");

    if (mode === "signup" && (!fullName || !/^\+?[0-9]{10,15}$/.test(phone))) {
      setError("Enter your full name and a phone number with 10–15 digits.");
      return;
    }
    if ((mode === "signup" || mode === "reset") && password !== fields.get("confirm-password")) {
      setError("Passwords do not match.");
      return;
    }

    submitting.current = true;
    setLoading(true);
    try {
      if (mode === "signup") {
        const data = await registerWithEmail(fullName, phone, email, password);
        if (!data.session) setMessage("Check your email for the confirmation link.");
      } else if (mode === "recover") {
        await resetPassword(email);
        setMessage("If an account exists for that address, you’ll receive a password reset link.");
      } else if (mode === "reset") {
        await updatePassword(password);
        await onPasswordUpdated();
      } else {
        await loginWithEmail(email, password);
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to continue. Please try again.");
    } finally {
      submitting.current = false;
      setLoading(false);
    }
  }

  return <main className="public-auth" data-theme={theme}>
    <aside className="auth-aside"><Brand />
      <div><span className="public-icon"><ShieldCheck size={24} aria-hidden="true" /></span>
        <h2>Your healthcare, in one place.</h2>
        <p>Manage appointments and keep private health documents in your Mediqo account.</p>
      </div>
      {recoveryRequired ? <Button variant="outline" onClick={onCancelRecovery}>Cancel password reset</Button>
        : <PublicLink href="/" className="public-text-link">Back to homepage</PublicLink>}
    </aside>
    <section className="auth-form-shell" aria-labelledby="auth-title">
      <div className="auth-form-content">
        <h1 id="auth-title">{title}</h1><p>{
          !validRecovery ? "Open the reset link from your email or request a new link."
            : mode === "signin" && passwordUpdated ? "Your password was updated. Sign in with your new password." : description
        }</p>
        {validRecovery && <form key={mode} onSubmit={handleSubmit}>
          {mode === "signup" && <>
            <label>Full name<input className="ds-control" name="name" autoComplete="name" required /></label>
            <label>Phone number<input className="ds-control" name="phone" type="tel" autoComplete="tel" required /></label>
          </>}
          {mode !== "reset" && <label>Email address<input ref={emailRef} className="ds-control" name="email"
            type="email" autoComplete="email" required /></label>}
          {mode !== "recover" && <Password label="Password" name="password"
            autoComplete={mode === "signup" || mode === "reset" ? "new-password" : "current-password"} />}
          {(mode === "signup" || mode === "reset") && <Password label="Confirm password" name="confirm-password" autoComplete="new-password" />}
          {error && <p className="public-form-error" role="alert">{error}</p>}
          {message && <p role="status">{message}</p>}
          <Button type="submit" busy={loading}>{loading ? busyLabel : submitLabel}</Button>
        </form>}
        {recoveryRequired && !recovering && <div className="auth-links"><Button variant="outline" onClick={onCancelRecovery}>Request a new reset link</Button></div>}
        {!recoveryRequired && <div className="auth-links">
          {mode === "signin" ? <>
            <Button variant="ghost" disabled={loading} onClick={() => switchMode("signup")}>Create a patient account</Button>
            <Button variant="ghost" disabled={loading} onClick={() => switchMode("recover")}>Forgot password?</Button>
          </> : <>
            <Button variant="ghost" disabled={loading} onClick={() => switchMode("signin")}>Back to sign in</Button>
            {!validRecovery && <Button variant="outline" onClick={() => switchMode("recover")}>Request a reset link</Button>}
          </>}
        </div>}
      </div>
    </section>
  </main>;
}
