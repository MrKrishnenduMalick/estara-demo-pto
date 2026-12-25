import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = { title: { default: "ESTARA", template: "%s · ESTARA" }, description: "Turn incoming property enquiries into qualified sales opportunities and site visits." };
export const viewport: Viewport = { themeColor: "#f5f6f3" };

export default function Root({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
