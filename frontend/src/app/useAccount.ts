import { useEffect, useRef, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { API_URL } from "../lib/api";
import { sessionSnapshot, setSessionSnapshot } from "../lib/session";
import { isRecoveryLocation, isRole, type Role } from "./routes";

export interface OrganizationSummary {
  id: number;
  name: string;
  type: string;
  city: string;
  state: string;
  role: string;
  verification_status: "PENDING" | "APPROVED" | "REJECTED" | "SUSPENDED";
  is_active: boolean;
  departments?: string[];
}

interface Profile {
  id: number;
  email: string;
  full_name?: string;
  role: Role;
  organizations?: OrganizationSummary[];
}

export function useAccount(syncProfile = true) {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [verified, setVerified] = useState<{ token: string; profile?: Profile; error?: string }>();
  const [attempt, setAttempt] = useState(0);
  const [recovering, setRecovering] = useState(false);
  const [recoveryRequired, setRecoveryRequired] = useState(() => isRecoveryLocation(window.location.href));
  const [logout, setLogout] = useState<"idle" | "pending" | "failed">("idle");
  const signingOut = useRef(false);
  const recoverySession = useRef(recoveryRequired);
  const latestToken = useRef<string | null>(null);
  const token = session?.access_token;

  useEffect(() => {
    let mounted = true;
    let unsubscribe: (() => void) | undefined;
    void import("../lib/supabase").then(({ supabase }) => {
      if (!mounted) return;
      const { data: { subscription } } = supabase.auth.onAuthStateChange((event, next) => {
        if (signingOut.current && next) return;
        if (event === "PASSWORD_RECOVERY" && next) {
          recoverySession.current = true;
          setRecoveryRequired(true);
          setRecovering(true);
          setVerified(undefined);
          setSessionSnapshot(null);
        } else if (!next && event === "SIGNED_OUT") {
          recoverySession.current = false;
          setRecoveryRequired(false);
          setRecovering(false);
        }
        latestToken.current = recoverySession.current ? null : next?.access_token ?? null;
        if (sessionSnapshot() !== latestToken.current) setSessionSnapshot(null);
        setSession(previous => previous !== undefined &&
          previous?.access_token === next?.access_token ? previous : next);
        if (event === "USER_UPDATED" && next) {
          setSessionSnapshot(null);
          setVerified(undefined);
          setAttempt(previous => previous + 1);
        }
        if (!next) setVerified(undefined);
      });
      unsubscribe = () => subscription.unsubscribe();
    }).catch(() => {
      if (mounted) setSession(null);
    });
    return () => {
      mounted = false;
      unsubscribe?.();
      setSessionSnapshot(null);
    };
  }, []);

  useEffect(() => {
    if (!syncProfile || !token || logout !== "idle" || recoveryRequired) return;
    const accessToken = token;
    const controller = new AbortController();
    const isCurrent = () => !controller.signal.aborted && latestToken.current === accessToken;
    async function verify() {
      try {
        const response = await fetch(`${API_URL}/profile/sync/`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}` },
          cache: "no-store",
          signal: controller.signal,
        });
        const profile = await response.json();
        if (!response.ok) throw new Error(profile.error || "Unable to verify your account.");
        if (!isRole(profile.role) || !Number.isSafeInteger(profile.id)) {
          throw new Error("Your account role could not be verified.");
        }
        if (isCurrent()) {
          setSessionSnapshot(accessToken);
          setVerified({ token: accessToken, profile });
        }
      } catch (error) {
        if (isCurrent()) {
          setVerified({ token: accessToken, error: error instanceof Error ? error.message : "Account verification failed." });
        }
      }
    }
    void verify();
    return () => controller.abort();
  }, [token, attempt, logout, recoveryRequired, syncProfile]);

  async function signOut() {
    if (signingOut.current) return false;
    signingOut.current = true;
    latestToken.current = null;
    setSessionSnapshot(null);
    setVerified(undefined);
    setLogout("pending");
    try {
      const { supabase } = await import("../lib/supabase");
      const { error } = await supabase.auth.signOut({ scope: "global" });
      if (error) throw error;
      recoverySession.current = false;
      setRecoveryRequired(false);
      setRecovering(false);
      setSession(null);
      setLogout("idle");
      return true;
    } catch {
      setLogout("failed");
      return false;
    } finally {
      signingOut.current = false;
    }
  }

  const result = verified?.token === token ? verified : undefined;
  return {
    loading: session === undefined || (!!session && !result),
    signedIn: !!session,
    subject: session?.user.id,
    profile: result?.profile,
    updateName: (full_name: string) => setVerified(previous =>
      previous?.profile && previous.token === latestToken.current
        ? { ...previous, profile: { ...previous.profile, full_name } } : previous),
    error: result?.error,
    recovering,
    recoveryRequired,
    retry: () => { setVerified(undefined); setAttempt(previous => previous + 1); },
    logout,
    signOut,
  };
}
