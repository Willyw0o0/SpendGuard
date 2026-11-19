// Runs before every test file.
import "@testing-library/jest-dom";
import { TextDecoder, TextEncoder } from "util";

// React Router 7 uses TextEncoder, which jsdom does not provide.
Object.assign(globalThis, { TextEncoder, TextDecoder });

afterEach(() => {
  jest.restoreAllMocks();
  window.sessionStorage.clear();
});
