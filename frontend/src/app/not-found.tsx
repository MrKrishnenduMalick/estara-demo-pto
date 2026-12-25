import Link from "next/link";
export default function NotFound() { return <main className="grid min-h-dvh place-items-center px-4 text-center"><div><h1>This page does not exist</h1><p className="mt-2 text-soft">It may have moved or been taken offline.</p><Link className="link mt-4 inline-block" href="/">Go to ESTARA</Link></div></main>; }
