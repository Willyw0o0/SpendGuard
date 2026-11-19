// Jest runs the component tests in a fake browser (jsdom).
// ts-jest compiles TypeScript. CSS imports become empty objects.
/** @type {import('jest').Config} */
module.exports = {
  testEnvironment: "jsdom",
  roots: ["<rootDir>/tests"],
  setupFilesAfterEnv: ["<rootDir>/tests/setup.ts"],
  transform: {
    "^.+\\.tsx?$": ["ts-jest", { tsconfig: { jsx: "react-jsx", module: "commonjs", esModuleInterop: true, isolatedModules: true } }],
  },
  moduleNameMapper: { "\\.css$": "identity-obj-proxy" },
  collectCoverageFrom: ["src/**/*.{ts,tsx}", "!src/main.tsx"],
};
