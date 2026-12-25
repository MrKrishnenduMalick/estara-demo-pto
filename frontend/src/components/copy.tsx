"use client";
import { Check, Copy } from "lucide-react";
import { useState } from "react";
export function CopyText({ text, block }: { text: string; block?: boolean }) {
  const [ok, setOk] = useState(false);
  return <span className={block ? "flex items-start gap-2 rounded-lg bg-wash p-3" : "inline-flex items-center gap-1.5"}><code className={block ? "min-w-0 flex-1 text-[13px] break-all whitespace-pre-wrap" : "text-[13px] break-all"}>{text}</code><button type="button" aria-label="Copy" className="shrink-0 rounded p-1 hover:bg-line" onClick={async () => { await navigator.clipboard.writeText(text); setOk(true); setTimeout(() => setOk(false), 1500); }}>{ok ? <Check size={15} /> : <Copy size={15} />}</button></span>;
}
