import React, { useEffect, useState } from "react";

export function useLoad<T>(fn: () => Promise<T>, deps: any[] = []): [T | undefined, () => void, string | undefined] {
  const [data, setData] = useState<T>();
  const [err, setErr] = useState<string>();
  const [n, setN] = useState(0);
  useEffect(() => { let live = true; fn().then(d => live && (setData(d), setErr(undefined))).catch(e => live && setErr(String(e.message || e))); return () => { live = false; }; }, [...deps, n]);
  return [data, () => setN(x => x + 1), err];
}

export const Chip = ({ kind, children, title }: { kind: string; children: React.ReactNode; title?: string }) =>
  <span className={`chip chip-${kind}`} title={title}>{children}</span>;

export function EligibilityChip({ label, evidence }: { label: string; evidence?: string | null }) {
  const text = { eligible: "Eligible", ineligible: "Ineligible", needs_verification: "Needs verification" }[label] || label;
  return <Chip kind={label} title={evidence || "No statement about sponsorship found"}>{text}</Chip>;
}

export function Err({ msg }: { msg?: string }) { return msg ? <div className="err">{msg}</div> : null; }

export function Section({ title, children, right }: { title: string; children: React.ReactNode; right?: React.ReactNode }) {
  return <section className="card"><div className="card-h"><h2>{title}</h2><div>{right}</div></div>{children}</section>;
}

export function Busy({ on }: { on: boolean }) { return on ? <span className="muted"> working…</span> : null; }
