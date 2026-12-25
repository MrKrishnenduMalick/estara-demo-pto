import type { NextConfig } from "next";

const prod = process.env.NODE_ENV === "production";
const voice = (process.env.NEXT_PUBLIC_VOICE_URL ?? "http://localhost:8001").replace(/^http/, "ws");
const api = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"; // public forms are sent straight to the API
const csp = [
  "default-src 'self'", "base-uri 'self'", "frame-ancestors 'none'", "form-action 'self'", "object-src 'none'",
  `script-src 'self' 'unsafe-inline'${prod ? "" : " 'unsafe-eval'"}`, "style-src 'self' 'unsafe-inline'", "font-src 'self'",
  "img-src 'self' data: blob: https:", "media-src 'self' blob:", "worker-src 'self' blob:", `connect-src 'self' ${api} ${voice}${prod ? "" : " ws:"}`,
].join("; ");

const config: NextConfig = {
  poweredByHeader: false,
  output: "standalone",
  headers: async () => [{ source: "/(.*)", headers: [
    { key: "Content-Security-Policy", value: csp }, { key: "X-Content-Type-Options", value: "nosniff" }, { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self)" }, ...(prod ? [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }] : []),
  ] }],
};
export default config;
