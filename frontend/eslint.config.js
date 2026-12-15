// ESLint flat config: recommended JS + TypeScript rules; Prettier owns formatting (ADR 0007).
import js from "@eslint/js";
import tseslint from "typescript-eslint";
import prettier from "eslint-config-prettier";
import globals from "globals";

export default tseslint.config(
  { ignores: ["dist/", "public/", "node_modules/"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    languageOptions: { globals: { ...globals.browser } },
    rules: {
      // `let { a, b = 0 } = x` where only b is reassigned is fine.
      "prefer-const": ["error", { destructuring: "all" }],
    },
  },
  {
    files: ["mock/**/*.{ts,mjs,js}", "vite.config.ts", "eslint.config.js"],
    languageOptions: { globals: { ...globals.node } },
  },
  prettier,
);
