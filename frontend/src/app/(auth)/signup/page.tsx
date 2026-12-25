import type { Metadata } from "next";
import { Suspense } from "react";
import { Signup } from "@/components/auth";

export const metadata: Metadata = { title: "Create account" };
export default function Page() { return <Suspense><Signup /></Suspense>; }
