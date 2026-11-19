// Keeps the login in sessionStorage: it survives a page refresh but is
// cleared when the tab closes. See docs/design/026-web-portal.md for why this
// and not localStorage or a cookie. Storage can throw (private mode, blocked
// site data), so every call is wrapped and the app still works without it.

import type { Session } from "../api/types";

const KEY = "spendguard.session";

export function loadSession(): Session | null {
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<Session>;
    if (typeof value.token === "string" && value.username && value.role) {
      return value as Session;
    }
  } catch {
    // fall through: treat as logged out
  }
  return null;
}

export function saveSession(session: Session): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(session));
  } catch {
    // the login still works for this page view
  }
}

export function clearSession(): void {
  try {
    window.sessionStorage.removeItem(KEY);
  } catch {
    // nothing to clear
  }
}
