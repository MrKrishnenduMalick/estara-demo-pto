import next from "eslint-config-next/core-web-vitals";
import ts from "eslint-config-next/typescript";
const config = [{ ignores: [".next/**", "next-env.d.ts"] }, ...next, ...ts, { rules: {
  // Signing in or out and changing workspace reload the page on purpose, so nothing cached for one person is seen by another.
  "@next/next/no-location-assign-relative-destination": "off",
  // Pictures here are customers' own addresses or generated codes; there is nothing for the image optimiser to do.
  "@next/next/no-img-element": "off",
  "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
} }];
export default config;
