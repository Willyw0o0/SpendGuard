import { NavLink, Outlet } from "react-router";
import { useAuth } from "../auth/AuthContext";

export function Layout() {
  const { session, logout } = useAuth();
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">SpendGuard</span>
        <nav aria-label="Main">
          <NavLink to="/transactions">Transactions</NavLink>
          <NavLink to="/review">Review queue</NavLink>
          <NavLink to="/assistant">Assistant</NavLink>
        </nav>
        <span className="who">
          {session?.username} <span className="role">({session?.role} role)</span>
          <button type="button" className="link" onClick={logout}>
            Log out
          </button>
        </span>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
