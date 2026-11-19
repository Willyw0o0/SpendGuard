import { ApiError, createClient, login, toQueryString } from "../src/api/client";
import { mockFetch } from "./helpers";

describe("toQueryString", () => {
  it("drops empty values and encodes the rest", () => {
    expect(toQueryString({ category: "gift_cards", country: "", limit: 25, x: undefined })).toBe(
      "?category=gift_cards&limit=25",
    );
    expect(toQueryString({})).toBe("");
  });
});

describe("api client", () => {
  it("sends the bearer token and parses JSON", async () => {
    const { calls } = mockFetch({
      "GET /api/transactions": { body: { items: [], total: 0, limit: 25, offset: 0 } },
    });
    const page = await createClient("abc").listTransactions({ sort: "score" });
    expect(page.total).toBe(0);
    expect(calls[0].headers.Authorization).toBe("Bearer abc");
    expect(calls[0].query.get("sort")).toBe("score");
  });

  it("turns API errors into ApiError with the server message", async () => {
    mockFetch({
      "GET /api/transactions": {
        status: 400,
        body: { error: "validation_error", message: "Some fields are invalid." },
      },
    });
    await expect(createClient("abc").listTransactions({})).rejects.toMatchObject({
      status: 400,
      code: "validation_error",
      message: "Some fields are invalid.",
    });
  });

  it("calls onUnauthorized when the token is rejected", async () => {
    mockFetch({ "GET /api/transactions/x/score": { status: 401, body: { error: "invalid_token" } } });
    const logout = jest.fn();
    await expect(createClient("old", logout).getScore("x")).rejects.toBeInstanceOf(ApiError);
    expect(logout).toHaveBeenCalledTimes(1);
  });

  it("does not log out on a failed login", async () => {
    mockFetch({ "POST /api/auth/login": { status: 401, body: { message: "Username or password is wrong." } } });
    await expect(login("a", "b")).rejects.toThrow("Username or password is wrong.");
  });

  it("reports a network failure clearly", async () => {
    globalThis.fetch = jest.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(createClient("abc").savedQuestions()).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });

  it("raises GraphQL errors even though the status is 200", async () => {
    mockFetch({ "POST /api/graphql": { body: { data: null, errors: [{ message: "Not authenticated" }] } } });
    await expect(createClient("abc").graphql("{ x }")).rejects.toThrow("Not authenticated");
  });

  it("posts assistant questions to the assistant service", async () => {
    const { calls } = mockFetch({ "POST /assistant-api/ask": { body: { text: "42" } } });
    await createClient("abc").ask("How many?");
    expect(calls[0].body).toEqual({ question: "How many?" });
  });
});
