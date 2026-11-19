// Holds the logged in user and gives every page an API client with the token.

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { createClient, login as apiLogin, type Client } from "../api/client";
import type { Session } from "../api/types";
import { clearSession, loadSession, saveSession } from "./session";

interface AuthValue {
  session: Session | null;
  client: Client | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({
  children,
  initialSession,
}: {
  children: ReactNode;
  /** Tests pass a session here; the app reads sessionStorage. */
  initialSession?: Session | null;
}) {
  const [session, setSession] = useState<Session | null>(() =>
    initialSession !== undefined ? initialSession : loadSession(),
  );

  const logout = useCallback(() => {
    clearSession();
    setSession(null);
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const result = await apiLogin(username, password);
    const next: Session = { token: result.access_token, username, role: result.role };
    saveSession(next);
    setSession(next);
  }, []);

  // A new client only when the token changes, so pages do not refetch on every render.
  // A 401 from any call (expired token) logs the user out.
  const client = useMemo(
    () => (session ? createClient(session.token, logout) : null),
    [session, logout],
  );

  const value = useMemo(() => ({ session, client, login, logout }), [session, client, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/** For pages behind RequireAuth, where a client always exists. */
export function useClient(): Client {
  const { client } = useAuth();
  if (!client) throw new Error("useClient needs a logged in user");
  return client;
}
