import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import { api, fmtTime } from "./api";
import Jobs from "./pages/Jobs";
import Tracker from "./pages/Tracker";
import { ApplicationDetail, ReviewQueue } from "./pages/Review";
import { Activity, Connections, Emails, Letters, Preferences, Profile } from "./pages/Other";
import { useLoad } from "./ui";

const TABS = [
  ["today", "Today's jobs"], ["saved", "Saved jobs"], ["tracker", "Tracker"], ["review", "Review queue"],
  ["letters", "Cover letters"], ["emails", "Email updates"], ["profile", "Profile & answers"],
  ["prefs", "Preferences & automations"], ["connections", "Connections"], ["activity", "Activity log"],
] as const;

function App() {
  const [tab, setTab] = useState<string>("today");
  const [appId, setAppId] = useState<string | null>(null);
  const [st] = useLoad<any>(() => api("/status"), [tab]);
  const [notes, reloadNotes] = useLoad<any[]>(() => api("/notifications"), [tab]);
  const unread = notes?.filter(n => !n.read) || [];
  const open = (id: string) => { setAppId(id); setTab("app"); };
  const badge = (k: string) => {
    const c = st?.counts || {};
    const n = { profile: c.facts_to_confirm, emails: c.emails_to_review }[k];
    return n ? <span className="badge">{n}</span> : null;
  };
  return <div className="layout">
    <nav>
      <h1>Job Search Agent</h1>
      {TABS.map(([k, l]) => <button key={k} className={tab === k ? "active" : ""} onClick={() => { setTab(k); setAppId(null); }}>{l}{badge(k)}</button>)}
      <div className="muted small">Runs only on this Mac. Never submits or sends anything without you.</div>
    </nav>
    <main>
      {st && st.llm === "none" && <div className="warn">Claude is not connected, so fact extraction and cover letters are off. Add your key under Connections.</div>}
      {unread.length > 0 && <div className="note">{unread.slice(0, 3).map(n => <div key={n.id}><b>{n.title}</b>: {n.body} <span className="muted">{fmtTime(n.created_at)}</span></div>)}
        <button onClick={async () => { await api("/notifications/read", { body: {} }); reloadNotes(); }}>Dismiss</button></div>}
      {tab === "today" && <Jobs list="today" onOpenApp={open} />}
      {tab === "saved" && <Jobs list="saved" onOpenApp={open} />}
      {tab === "tracker" && <Tracker onOpenApp={open} />}
      {tab === "review" && <ReviewQueue onOpenApp={open} />}
      {tab === "app" && appId && <ApplicationDetail id={appId} onBack={() => setTab("review")} />}
      {tab === "letters" && <Letters onOpenApp={open} />}
      {tab === "emails" && <Emails />}
      {tab === "profile" && <Profile />}
      {tab === "prefs" && <Preferences />}
      {tab === "connections" && <Connections />}
      {tab === "activity" && <Activity />}
    </main>
  </div>;
}

createRoot(document.getElementById("root")!).render(<App />);
