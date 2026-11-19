import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockFetch, renderApp } from "./helpers";

const EMPTY_PAGE = { items: [], total: 0, limit: 25, offset: 0 };

describe("LoginPage", () => {
  it("signs in, stores the session, and opens the explorer", async () => {
    const { calls } = mockFetch({
      "POST /api/auth/login": { body: { access_token: "jwt-1", role: "analyst", expires_in: 3600 } },
      "GET /api/transactions": { body: EMPTY_PAGE },
    });
    renderApp("/login", null);

    await userEvent.type(screen.getByLabelText("Username"), "analyst");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Transactions" })).toBeInTheDocument();
    expect(calls[0].body).toEqual({ username: "analyst", password: "secret" });
    // The explorer call carries the new token.
    await waitFor(() => expect(calls[1].headers.Authorization).toBe("Bearer jwt-1"));
    expect(JSON.parse(window.sessionStorage.getItem("spendguard.session")!)).toMatchObject({
      token: "jwt-1",
      role: "analyst",
    });
  });

  it("shows the server message on wrong credentials", async () => {
    mockFetch({
      "POST /api/auth/login": {
        status: 401,
        body: { error: "invalid_credentials", message: "Username or password is wrong." },
      },
    });
    renderApp("/login", null);
    await userEvent.type(screen.getByLabelText("Username"), "analyst");
    await userEvent.type(screen.getByLabelText("Password"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Username or password is wrong.");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("sends logged out users to login, then back where they were going", async () => {
    mockFetch({
      "POST /api/auth/login": { body: { access_token: "jwt-2", role: "admin", expires_in: 3600 } },
      "POST /api/graphql": { body: { data: { transactions: { total: 0, items: [] } } } },
    });
    renderApp("/review", null);
    expect(screen.getByRole("heading", { name: "SpendGuard" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Username"), "admin");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Review queue" })).toBeInTheDocument();
  });

  it("logs out from the top bar", async () => {
    mockFetch({ "GET /api/transactions": { body: EMPTY_PAGE } });
    renderApp("/transactions");
    await userEvent.click(screen.getByRole("button", { name: "Log out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("returns to login when the token has expired", async () => {
    mockFetch({ "GET /api/transactions": { status: 401, body: { error: "invalid_token" } } });
    renderApp("/transactions");
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
