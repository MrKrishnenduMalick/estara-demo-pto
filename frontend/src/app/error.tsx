"use client";
export default function Error({ reset }: { reset: () => void }) { return <main className="grid min-h-[60vh] place-items-center px-4 text-center"><div><h1>Something went wrong</h1><p className="mt-2 text-soft">Nothing you saved is lost.</p><button className="link mt-4" onClick={reset}>Try again</button></div></main>; }
