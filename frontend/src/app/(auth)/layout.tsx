import { Logo } from "@/components/shell";
export default function Auth({ children }: { children: React.ReactNode }) {
  return <main className="grid min-h-dvh place-items-center px-4 py-10"><div className="w-full max-w-[400px]"><p className="mb-2"><Logo large /></p><p className="mb-8 text-soft">Real estate CRM with inbound voice operations</p>{children}</div></main>;
}
