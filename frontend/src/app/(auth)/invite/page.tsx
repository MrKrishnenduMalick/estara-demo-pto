import type { Metadata } from "next";
import { Suspense } from "react";
import { Invite } from "@/components/auth";

export const metadata: Metadata = { title: "Join a workspace" };
export default function Page() { return <Suspense><Invite /></Suspense>; }
