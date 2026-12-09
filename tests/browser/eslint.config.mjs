import js from "@eslint/js";
import globals from "globals";

export default [{
  files: ["findery/static/**/*.js"],
  languageOptions: { ecmaVersion: 2022, globals: globals.browser },
  rules: {
    ...js.configs.recommended.rules,
    complexity: ["error", 12],
    eqeqeq: ["error", "always", { null: "ignore" }],
    "no-var": "error",
    "prefer-const": "error",
  },
}];
