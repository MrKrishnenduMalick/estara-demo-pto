"use client";
import { Mic, PhoneOff, Send } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Row } from "@/lib/api";
import { words } from "@/lib/format";
import { Button, Card, Go, useAction } from "./ui";
import { Turns } from "./conversation";

/** Text chat and browser calls. Both run the same agent code as a phone call. */
export function TryAgent({ id }: { id: string }) {
  const [conv, setConv] = useState<string | null>(null);
  const [turns, setTurns] = useState<Row[]>([]);
  const [stats, setStats] = useState<Row | null>(null);
  const [text, setText] = useState("");
  const { busy, run } = useAction();
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "nearest" }); }, [turns]);
  const start = () => run(async () => { const r = await api("POST", `/agents/${id}/conversations`, {}); setConv(r.id); setStats(null); setTurns([{ turn_no: 0, role: "assistant", text: r.message }]); });
  const say = () => run(async () => {
    const t = text.trim(); if (!t) return;
    const n = turns.length; setText(""); setTurns((x) => [...x, { turn_no: n, role: "user", text: t }]);
    const r = await api("POST", `/conversations/${conv}/say`, { text: t });
    setTurns((x) => [...x, { turn_no: n + 1, role: "assistant", text: r.sentences.join(" ") }]); setStats(r.stats);
    if (r.control) setTurns((x) => [...x, { turn_no: n + 2, role: "assistant", text: r.control.type === "end" ? "[The agent ended the conversation]" : "[On a phone call, a person would be rung now]" }]);
  });
  return <div className="grid gap-5 lg:grid-cols-2">
    <Card title="Chat with it" action={conv && <span className="flex gap-3"><Go href={`/conversations/${conv}`}>Details</Go><button className="link" onClick={start}>Start again</button></span>}>
      {!conv ? <div className="py-6 text-center"><p className="mb-4 text-soft">Creates a real contact and real tasks in this workspace, so use made-up details.</p><Button kind="main" disabled={busy} onClick={start}>Start a chat</Button></div> : <><div className="max-h-[52vh] min-h-52 overflow-y-auto pr-1"><Turns turns={turns} />{busy && <p className="mt-3 text-soft">Thinking…</p>}<div ref={end} /></div>
        <form className="mt-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); void say(); }}><input className="field" aria-label="Message" placeholder="Write in any language" value={text} onChange={(e) => setText(e.target.value)} /><Button type="submit" kind="main" disabled={busy || !text.trim()} aria-label="Send"><Send size={17} /></Button></form>
        {stats && <p className="mt-3 text-[13px] text-soft">First sentence after {stats.first_sentence_ms ?? "–"} ms. {stats.blocked ? `${stats.blocked} unsupported sentence${stats.blocked > 1 ? "s" : ""} stopped. ` : ""}{stats.tools.map((t: Row) => `${words(t.tool)}${t.ok ? "" : " (failed)"}`).join(", ")}</p>}</>}
    </Card>
    <BrowserCall id={id} />
  </div>;
}

function BrowserCall({ id }: { id: string }) {
  const [state, setState] = useState<"idle" | "joining" | "on">("idle");
  const [call, setCall] = useState<string | null>(null);
  const stop = useRef<() => void>(() => {});
  const { run } = useAction();
  useEffect(() => () => stop.current(), []);
  const start = () => run(async () => {
    setState("joining");
    try {
      const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } }).catch(() => { throw new Error("Allow the microphone to talk to the agent"); });
      const ctx = new AudioContext({ sampleRate: 16000 });
      stop.current = () => { mic.getTracks().forEach((t) => t.stop()); void ctx.close().catch(() => {}); setState("idle"); };
      const r = await api("POST", `/agents/${id}/web-call`).catch((e) => { stop.current(); throw e; });
      setCall(r.call_id);
      await ctx.audioWorklet.addModule("/mic.js");
      const ws = new WebSocket(r.url); ws.binaryType = "arraybuffer";
      const close = stop.current; stop.current = () => { ws.close(); close(); };
      let at = 0; let playing: AudioBufferSourceNode[] = [];
      ws.onopen = () => { const n = new AudioWorkletNode(ctx, "mic"); n.port.onmessage = (e) => ws.readyState === 1 && ws.send(e.data); ctx.createMediaStreamSource(mic).connect(n); setState("on"); };
      ws.onmessage = (e) => {
        if (typeof e.data === "string") { if (JSON.parse(e.data).event === "clear") { playing.forEach((p) => p.stop()); playing = []; at = 0; } return; }
        const pcm = new Int16Array(e.data), b = ctx.createBuffer(1, pcm.length, 16000), ch = b.getChannelData(0);
        for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i]! / 32768;
        const s = ctx.createBufferSource(); s.buffer = b; s.connect(ctx.destination); at = Math.max(at, ctx.currentTime + .04); s.start(at); at += b.duration; playing.push(s); s.onended = () => { playing = playing.filter((p) => p !== s); };
      };
      ws.onclose = () => close();
    } catch (e) { setState("idle"); throw e; }
  });
  return <Card title="Live browser conversation"><p className="text-soft">Speak naturally through your microphone. No phone number or telephony account is needed. ESTARA uses the connected Deepgram, LLM and Rumik Silk services and its real CRM tools. Provider usage may be charged.</p><div className="mt-5 flex flex-wrap items-center gap-3">{state === "idle" ? <Button kind="main" onClick={start}><Mic size={17} />Start Conversation</Button> : <Button kind="danger" onClick={() => stop.current()}><PhoneOff size={17} />{state === "on" ? "Hang up" : "Cancel"}</Button>}<span role="status" className="text-soft">{state === "on" ? "Connected. Just talk." : state === "joining" ? "Connecting…" : ""}</span>{call && <Go href={`/calls/${call}`}>Follow this call</Go>}</div></Card>;
}
