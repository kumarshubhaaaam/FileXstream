import { Activity, BarChart3, Film, Flag, LogOut, Megaphone, Server, ToggleLeft, Users } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import Logo from "../components/Logo";
import { adminApi, ApiError } from "../lib/api";

type View = "overview" | "users" | "providers" | "savefiles" | "announcements" | "moderation" | "health";
const NAV: { id: View; label: string; icon: typeof Users }[] = [
  { id: "overview", label: "Overview", icon: BarChart3 },
  { id: "users", label: "Users", icon: Users },
  { id: "providers", label: "Providers", icon: ToggleLeft },
  { id: "savefiles", label: "SaveFiles", icon: Film },
  { id: "announcements", label: "Announcements", icon: Megaphone },
  { id: "moderation", label: "Moderation", icon: Flag },
  { id: "health", label: "Server health", icon: Server },
];

const when = (ts?: number) => (ts ? new Date(ts * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");

function useLoad<T>(path: string, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState("");
  const reload = useCallback(() => {
    adminApi.call<T>("GET", path).then(setData).catch((e) => {
      if (e instanceof ApiError && e.status === 401) { adminApi.setToken(""); location.reload(); }
      setErr(e.message);
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { reload(); }, [reload]);
  return { data, err, reload };
}

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return <div className="stat"><div className="label">{label}</div><div className="v">{value}</div></div>;
}

// ------------------------------------------------------------------ views
function Overview() {
  const { data: d, err } = useLoad<any>("/overview");
  const { data: fails } = useLoad<any[]>("/failures?limit=25");
  if (err) return <p className="err">{err}</p>;
  if (!d) return <p className="sub">Loading…</p>;
  const max = Math.max(1, ...d.daily.map((x: any) => x.sessions));
  return (
    <>
      <div className="stats">
        <Stat label="Registered users" value={d.users.total} />
        <Stat label="Daily active" value={d.users.dau} />
        <Stat label="Monthly active" value={d.users.mau} />
        <Stat label="New this week" value={d.users.new_7d} />
        <Stat label="Sessions today" value={d.sessions.today} />
        <Stat label="Sessions 30 days" value={d.sessions.month} />
        <Stat label="Failures 24h" value={d.failures_24h} />
        <Stat label="Open reports" value={d.open_reports} />
      </div>
      <div className="panel"><h2>Streaming sessions · last 14 days</h2>
        {d.daily.length ? <div className="bars" style={{ paddingBottom: 34 }}>{d.daily.map((x: any) => <div key={x.date} className="bar" title={`${x.date}: ${x.sessions}`} style={{ height: `${(x.sessions / max) * 100}%` }}><span>{x.date.slice(5)}</span></div>)}</div> : <div className="pad sub">No sessions yet.</div>}
      </div>
      <div className="panel"><h2>Provider statistics · 30 days</h2><div className="tbl-wrap">
        <table className="t"><thead><tr><th>Provider</th><th>Sessions</th><th>Failures</th></tr></thead><tbody>
          {d.providers.map((p: any) => <tr key={p.provider}><td>{p.provider || "unknown"}</td><td className="mono">{p.sessions}</td><td className="mono">{p.failures}</td></tr>)}
          {!d.providers.length && <tr><td colSpan={3} className="sub">No data yet.</td></tr>}</tbody></table></div></div>
      <div className="panel"><h2>Failed playback reports</h2><div className="tbl-wrap">
        <table className="t"><thead><tr><th>When</th><th>Stage</th><th>Provider</th><th>Error</th><th>URL</th></tr></thead><tbody>
          {(fails ?? []).map((f) => <tr key={f.id}><td>{when(f.created_at)}</td><td>{f.stage}</td><td>{f.provider || "—"}</td><td>{f.error}</td><td style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.url}</td></tr>)}
          {fails && !fails.length && <tr><td colSpan={5} className="sub">No failures recorded.</td></tr>}</tbody></table></div></div>
    </>
  );
}

function UsersView() {
  const [q, setQ] = useState(""); const [applied, setApplied] = useState("");
  const { data, reload } = useLoad<{ total: number; items: any[] }>(`/users?q=${encodeURIComponent(applied)}`);
  const ban = async (u: any) => { await adminApi.call("PUT", `/users/${u.tg_id}/ban`, { banned: !u.banned }); reload(); };
  const wipe = async (u: any) => { if (confirm(`Delete history and saved videos for ${u.tg_id}?`)) { await adminApi.call("DELETE", `/users/${u.tg_id}/data`); reload(); } };
  return (
    <>
      <form className="toolbar" onSubmit={(e) => { e.preventDefault(); setApplied(q); }}>
        <input className="in" placeholder="Search by name, @username or Telegram ID" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn sm">Search</button>
      </form>
      <div className="panel"><div className="tbl-wrap"><table className="t"><thead><tr><th>User</th><th>Telegram ID</th><th>Joined</th><th>Last seen</th><th>Status</th><th /></tr></thead><tbody>
        {(data?.items ?? []).map((u) => (
          <tr key={u.id}><td>{u.first_name} {u.last_name}{u.username && <span className="sub"> @{u.username}</span>}</td><td className="mono">{u.tg_id}</td><td>{when(u.created_at)}</td><td>{when(u.last_seen)}</td>
            <td><span className={`pill ${u.banned ? "bad" : "ok"}`}>{u.banned ? "Suspended" : "Active"}</span></td>
            <td style={{ whiteSpace: "nowrap", textAlign: "right" }}><button className="btn ghost sm" onClick={() => ban(u)}>{u.banned ? "Reinstate" : "Suspend"}</button>{" "}<button className="btn danger sm" onClick={() => wipe(u)}>Wipe data</button></td></tr>))}
        {data && !data.items.length && <tr><td colSpan={6} className="sub">No users found.</td></tr>}</tbody></table></div></div>
      {data && <p className="meta">{data.total} total</p>}
    </>
  );
}

function ProvidersView() {
  const { data: s, reload } = useLoad<any>("/settings");
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { if (s && msg === null) setMsg(s.maintenance_message); }, [s, msg]);
  if (!s) return <p className="sub">Loading…</p>;
  const toggle = async (p: string, enabled: boolean) => { await adminApi.call("PUT", `/providers/${p}`, { enabled }); reload(); };
  const maint = async (enabled: boolean) => { await adminApi.call("PUT", "/maintenance", { enabled, message: msg || "We'll be right back." }); reload(); };
  return (
    <>
      <div className="panel"><h2>Provider availability</h2>
        {Object.entries(s.provider_names).map(([id, name]) => (
          <div className="cell" key={id}><span className="k">{name as string}</span>
            <button className="switch" role="switch" aria-checked={s.providers[id] !== false} aria-label={`Toggle ${name}`} onClick={() => toggle(id, s.providers[id] === false)} /></div>))}
      </div>
      <div className="panel"><h2>Maintenance mode</h2><div className="pad form">
        <input className="in" value={msg ?? ""} onChange={(e) => setMsg(e.target.value)} placeholder="Message shown to users" maxLength={300} />
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <button className={`btn sm ${s.maintenance ? "ghost" : ""}`} onClick={() => maint(!s.maintenance)}>{s.maintenance ? "Disable maintenance" : "Enable maintenance"}</button>
          <span className={`pill ${s.maintenance ? "bad" : "ok"}`}>{s.maintenance ? "Users are blocked" : "Live"}</span>
          {s.maintenance && <button className="btn ghost sm" onClick={() => maint(true)}>Update message</button>}
        </div></div></div>
    </>
  );
}

function SaveFilesView() {
  const { data: c, reload } = useLoad<any>("/savefiles/config");
  const { data: videos, reload: reloadV } = useLoad<any[]>("/savefiles/videos");
  const { data: logs, reload: reloadL } = useLoad<any[]>("/savefiles/logs?limit=50");
  const [key, setKey] = useState("");
  const [f, setF] = useState<any>(null);
  const [link, setLink] = useState("");
  const [vtitle, setVtitle] = useState("");
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (c && !f) setF({ mode: c.mode, embed_template: c.embed_template, api_base: c.api_base, info_path: c.info_path, play_path: c.play_path, auth_mode: c.auth_mode, key_param: c.key_param,
      require_approval: c.moderation.require_approval, allow_unverified: c.moderation.allow_unverified, require_public: c.moderation.require_public, block_premium_only: c.moderation.block_premium_only,
      max_duration_s: c.moderation.max_duration_s, blocked_words: (c.moderation.blocked_words ?? []).join(", ") });
  }, [c, f]);
  if (!c || !f) return <p className="sub">Loading…</p>;
  const set = (k: string, v: unknown) => setF({ ...f, [k]: v });
  const run = async (fn: () => Promise<unknown>, okText: string) => {
    setBusy(true); setNote(null);
    try { await fn(); setNote({ ok: true, text: okText }); } catch (e) { setNote({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); reload(); reloadV(); reloadL(); }
  };
  const body = (extra: object = {}) => ({
    mode: f.mode, embed_template: f.embed_template, api_base: f.api_base, info_path: f.info_path, play_path: f.play_path, auth_mode: f.auth_mode, key_param: f.key_param,
    moderation: { require_approval: f.require_approval, allow_unverified: f.allow_unverified, require_public: f.require_public, block_premium_only: f.block_premium_only, max_duration_s: Number(f.max_duration_s) || 0,
      blocked_words: String(f.blocked_words).split(",").map((x: string) => x.trim()).filter(Boolean) },
    ...extra,
  });
  const save = () => run(async () => { await adminApi.call("PUT", "/savefiles/config", body(key ? { api_key: key } : {})); setKey(""); }, "Configuration saved");
  const toggle = () => run(() => adminApi.call("PUT", "/savefiles/config", { enabled: !c.enabled }), c.enabled ? "Integration disabled" : "Integration enabled");
  const clearKey = () => { if (confirm("Remove the saved API key?")) run(() => adminApi.call("PUT", "/savefiles/config", { clear_key: true }), "API key removed"); };
  const test = () => run(async () => { const r = await adminApi.call<{ ok: boolean; message: string }>("POST", "/savefiles/test"); if (!r.ok) throw new Error(r.message); }, "Connection successful");
  const add = (e: React.FormEvent) => { e.preventDefault(); run(async () => { await adminApi.call("POST", "/savefiles/videos", { link, title: vtitle }); setLink(""); setVtitle(""); }, "Video added. Review it and approve it to allow streaming"); };
  const approve = (v: any, approved: boolean) => run(() => adminApi.call("PUT", `/savefiles/videos/${v.id}`, { approved }), approved ? "Video approved" : "Approval revoked");
  const del = (v: any) => { if (confirm("Remove this video from the list?")) run(() => adminApi.call("DELETE", `/savefiles/videos/${v.id}`), "Video removed"); };
  const st = c.status ?? {};
  const pillFor = (s: string) => (s === "approved" ? "ok" : s === "rejected" ? "bad" : "");
  return (
    <>
      {note && <p className={note.ok ? "sub" : "err"}>{note.text}</p>}
      <div className="panel"><h2>Connection</h2>
        <div className="cell"><span className="k">Enable SaveFiles integration</span>
          <button className="switch" role="switch" aria-checked={c.enabled} aria-label="Enable SaveFiles integration" onClick={toggle} /></div>
        <div className="cell"><span className="k">Status</span>
          <span><span className={`pill ${st.state === "ok" ? "ok" : st.state === "error" ? "bad" : ""}`}>{st.state === "ok" ? "Connected" : st.state === "error" ? "Error" : "Not tested"}</span>
            {st.message && st.state === "error" && <span className="hint" style={{ marginLeft: 8 }}>{st.message}</span>}</span></div>
        <div className="cell"><span className="k">Last tested</span><span className="mono">{when(st.checked_at)}</span></div>
        <div className="cell"><span className="k">Last successful API request</span><span className="mono">{c.last_success ? `${when(c.last_success.at)} · ${c.last_success.op}` : "—"}</span></div>
      </div>
      <div className="panel"><h2>API configuration</h2><div className="pad form">
        <div className="hint">Saved key: <span className="mono">{c.api_key_masked || "none"}</span>{c.key_source === "env" && " (from server environment)"}</div>
        <select className="in" value={f.mode} onChange={(e) => set("mode", e.target.value)} aria-label="Playback mode">
          <option value="auto">Auto: API first, embed player as fallback</option><option value="api">API only</option><option value="embed">Embed player only (no API key needed)</option></select>
        <input className="in" placeholder="Embed URL, e.g. https://streamhls.to/e/{code}" value={f.embed_template} onChange={(e) => set("embed_template", e.target.value)} />
        <input className="in" type="password" autoComplete="off" placeholder="Paste a new API key to replace it" value={key} onChange={(e) => setKey(e.target.value)} maxLength={256} />
        <input className="in" placeholder="API base URL" value={f.api_base} onChange={(e) => set("api_base", e.target.value)} />
        <input className="in" placeholder="Metadata path, e.g. /file/info?file_code={code}" value={f.info_path} onChange={(e) => set("info_path", e.target.value)} />
        <input className="in" placeholder="Delivery path, e.g. /file/direct_link?file_code={code}" value={f.play_path} onChange={(e) => set("play_path", e.target.value)} />
        <div style={{ display: "flex", gap: 8 }}>
          <select className="in" value={f.auth_mode} onChange={(e) => set("auth_mode", e.target.value)}><option value="query">Key in query string</option><option value="header">Key in header</option><option value="bearer">Bearer token</option></select>
          <input className="in" placeholder="Key parameter" value={f.key_param} onChange={(e) => set("key_param", e.target.value)} />
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn sm" disabled={busy} onClick={save}>Save configuration</button>
          <button className="btn ghost sm" disabled={busy} onClick={test}>Test connection</button>
          {c.api_key_masked && c.key_source === "admin" && <button className="btn danger sm" disabled={busy} onClick={clearKey}>Remove key</button>}
        </div></div></div>
      <div className="panel"><h2>Content moderation</h2>
        <div className="cell"><span className="k">Require admin approval before streaming</span><button className="switch" role="switch" aria-checked={f.require_approval} aria-label="Require admin approval" onClick={() => set("require_approval", !f.require_approval)} /></div>
        <div className="cell"><span className="k">Allow videos the API could not verify (embed only)</span><button className="switch" role="switch" aria-checked={f.allow_unverified} aria-label="Allow unverified videos" onClick={() => set("allow_unverified", !f.allow_unverified)} /></div>
        <div className="cell"><span className="k">Reject adult content (when the API can check it)</span><span className="pill ok">Always on</span></div>
        <div className="cell"><span className="k">Only public videos</span><button className="switch" role="switch" aria-checked={f.require_public} aria-label="Only public videos" onClick={() => set("require_public", !f.require_public)} /></div>
        <div className="cell"><span className="k">Block premium-only videos</span><button className="switch" role="switch" aria-checked={f.block_premium_only} aria-label="Block premium-only videos" onClick={() => set("block_premium_only", !f.block_premium_only)} /></div>
        <div className="pad form">
          <input className="in" type="number" min={0} placeholder="Maximum duration in seconds (0 = no limit)" value={f.max_duration_s} onChange={(e) => set("max_duration_s", e.target.value)} />
          <input className="in" placeholder="Blocked title words, comma separated" value={f.blocked_words} onChange={(e) => set("blocked_words", e.target.value)} />
          <div><button className="btn sm" disabled={busy} onClick={save}>Save moderation settings</button></div></div></div>
      <form className="panel" onSubmit={add}><h2>Add video</h2><div className="pad form">
        <input className="in" placeholder="SaveFiles link or file code" value={link} onChange={(e) => setLink(e.target.value)} required maxLength={2048} />
        <input className="in" placeholder="Title (used only if the API cannot verify the video)" value={vtitle} onChange={(e) => setVtitle(e.target.value)} maxLength={200} />
        <div><button className="btn sm" disabled={busy || !link}>Look up</button></div></div></form>
      <div className="panel"><h2>Approved video management</h2><div className="tbl-wrap"><table className="t"><thead><tr><th>Video</th><th>Status</th><th /></tr></thead><tbody>
        {(videos ?? []).map((v) => (
          <tr key={v.id}><td style={{ maxWidth: 320 }}><div style={{ fontWeight: 500 }}>{v.title || "Untitled"}</div><div className="meta mono">{v.id}</div></td>
            <td><span className={`pill ${pillFor(v.status)}`}>{v.status}</span>{v.verified === false && <span className="pill" style={{ marginLeft: 6 }}>unverified</span>}{v.reason && <div className="meta">{v.reason}</div>}</td>
            <td style={{ whiteSpace: "nowrap", textAlign: "right" }}>
              {v.status === "approved" ? <button className="btn ghost sm" disabled={busy} onClick={() => approve(v, false)}>Revoke</button> : <button className="btn sm" disabled={busy} onClick={() => approve(v, true)}>Approve</button>}{" "}
              <button className="btn danger sm" disabled={busy} onClick={() => del(v)}>Remove</button></td></tr>))}
        {videos && !videos.length && <tr><td colSpan={3} className="sub">No videos yet. Add one above.</td></tr>}</tbody></table></div></div>
      <div className="panel"><h2>API error log</h2><div className="tbl-wrap"><table className="t"><thead><tr><th>When</th><th>Request</th><th>Code</th><th>Message</th></tr></thead><tbody>
        {(logs ?? []).map((l) => <tr key={l.id}><td>{when(l.created_at)}</td><td className="mono">{l.op}{l.file_code ? ` · ${l.file_code}` : ""}</td><td>{l.code}</td><td>{l.message}</td></tr>)}
        {logs && !logs.length && <tr><td colSpan={4} className="sub">No errors recorded.</td></tr>}</tbody></table></div></div>
    </>
  );
}

function AnnouncementsView() {
  const { data, reload } = useLoad<any[]>("/announcements");
  const [title, setTitle] = useState(""); const [body, setBody] = useState("");
  const add = async (e: React.FormEvent) => { e.preventDefault(); await adminApi.call("POST", "/announcements", { title, body, active: true }); setTitle(""); setBody(""); reload(); };
  const flip = async (a: any) => { await adminApi.call("PUT", `/announcements/${a.id}`, { title: a.title, body: a.body, active: !a.active }); reload(); };
  const del = async (a: any) => { if (confirm("Delete this announcement?")) { await adminApi.call("DELETE", `/announcements/${a.id}`); reload(); } };
  return (
    <>
      <form className="panel" onSubmit={add}><h2>New announcement</h2><div className="pad form">
        <input className="in" placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} required />
        <textarea className="in" placeholder="Message" rows={3} value={body} onChange={(e) => setBody(e.target.value)} maxLength={600} required />
        <div><button className="btn sm">Publish</button></div></div></form>
      <div className="panel"><h2>Announcements</h2>
        {(data ?? []).map((a) => (
          <div className="cell" key={a.id}><div style={{ minWidth: 0 }}><div className="k">{a.title}</div><div className="hint">{a.body}</div></div>
            <div style={{ display: "flex", gap: 8, flex: "none" }}><button className="btn ghost sm" onClick={() => flip(a)}>{a.active ? "Hide" : "Show"}</button><button className="btn danger sm" onClick={() => del(a)}>Delete</button></div></div>))}
        {data && !data.length && <div className="pad sub">No announcements.</div>}</div>
    </>
  );
}

function ModerationView() {
  const { data: reports, reload } = useLoad<any[]>("/reports?status=open");
  const { data: s, reload: reloadS } = useLoad<any>("/settings");
  const act = async (r: any, action: string) => { await adminApi.call("PUT", `/reports/${r.id}`, { action }); reload(); reloadS(); };
  const unblock = async (kind: string, value: string) => { await adminApi.call("POST", "/unblock", { kind, value }); reloadS(); };
  return (
    <>
      <div className="panel"><h2>Open content reports</h2><div className="tbl-wrap"><table className="t"><thead><tr><th>When</th><th>Reason</th><th>Video</th><th /></tr></thead><tbody>
        {(reports ?? []).map((r) => (
          <tr key={r.id}><td>{when(r.created_at)}</td><td><span className="pill">{r.reason}</span></td>
            <td style={{ maxWidth: 320 }}><div style={{ fontWeight: 500 }}>{r.title || "Untitled"}</div><div className="meta" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.url}</div></td>
            <td style={{ whiteSpace: "nowrap", textAlign: "right" }}>
              <button className="btn ghost sm" onClick={() => act(r, "dismiss")}>Dismiss</button>{" "}
              <button className="btn sm" onClick={() => act(r, "block_video")}>Block video</button>{" "}
              <button className="btn danger sm" onClick={() => act(r, "block_host")}>Block host</button></td></tr>))}
        {reports && !reports.length && <tr><td colSpan={4} className="sub">Nothing to review.</td></tr>}</tbody></table></div></div>
      <div className="panel"><h2>Blocked</h2>
        {[...(s?.blocked_hosts ?? []).map((v: string) => ["host", v]), ...(s?.blocked_keys ?? []).map((v: string) => ["key", v])].map(([k, v]) => (
          <div className="cell" key={k + v}><span><span className="pill">{k}</span> <span className="mono" style={{ marginLeft: 8 }}>{v}</span></span><button className="btn ghost sm" onClick={() => unblock(k, v)}>Unblock</button></div>))}
        {s && !s.blocked_hosts.length && !s.blocked_keys.length && <div className="pad sub">No blocked hosts or videos.</div>}</div>
    </>
  );
}

function HealthView() {
  const { data: h, reload } = useLoad<any>("/health");
  useEffect(() => { const id = setInterval(reload, 15000); return () => clearInterval(id); }, [reload]);
  if (!h) return <p className="sub">Loading…</p>;
  const up = h.uptime_s; const upS = `${Math.floor(up / 86400)}d ${Math.floor((up % 86400) / 3600)}h ${Math.floor((up % 3600) / 60)}m`;
  return (
    <div className="stats">
      <Stat label="Database" value={<span className={`pill ${h.database ? "ok" : "bad"}`}>{h.database ? "Connected" : "Down"}</span>} />
      <Stat label="Uptime" value={upS} />
      <Stat label="Load (1m)" value={`${h.load[0].toFixed(2)} / ${h.cpu_count} cpu`} />
      <Stat label="Memory free" value={h.memory.available_mb ? `${h.memory.available_mb} MB` : "n/a"} />
      <Stat label="Disk free" value={`${h.disk.free_gb} GB`} />
      <Stat label="Bot mode" value={h.bot_mode} />
      <Stat label="SaveFiles API" value={<span className={`pill ${h.savefiles_configured ? "ok" : "bad"}`}>{h.savefiles_configured ? "Configured" : "Not configured"}</span>} />
      <Stat label="Python" value={h.python} />
    </div>
  );
}

// ------------------------------------------------------------------ shell
function Login({ onDone }: { onDone: () => void }) {
  const [u, setU] = useState(""); const [p, setP] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { const r = await adminApi.login(u, p); adminApi.setToken(r.token); onDone(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  return (
    <form className="login form" onSubmit={submit}>
      <div className="wordmark" style={{ marginBottom: 18 }}><Logo size={34} />File<i>/</i>XStrem <i>Admin</i></div>
      <input className="in" placeholder="Username" autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} />
      <input className="in" placeholder="Password" type="password" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} />
      {err && <div className="err">{err}</div>}
      <button className="btn" disabled={busy || !u || !p}>{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  );
}

export default function Admin() {
  const [authed, setAuthed] = useState(adminApi.hasToken);
  const [view, setView] = useState<View>("overview");
  if (!authed) return <Login onDone={() => setAuthed(true)} />;
  const titles: Record<View, string> = { overview: "Overview", users: "Users", providers: "Providers & maintenance", savefiles: "SaveFiles", announcements: "Announcements", moderation: "Moderation", health: "Server health" };
  return (
    <div className="adm">
      <aside className="adm-side">
        <div className="wordmark"><Logo size={26} />File<i>/</i>XStrem</div>
        {NAV.map(({ id, label, icon: I }) => <button key={id} className="adm-nav" aria-current={view === id ? "page" : undefined} onClick={() => setView(id)}><I size={17} strokeWidth={1.75} />{label}</button>)}
        <div style={{ flex: 1 }} />
        <button className="adm-nav" onClick={() => { adminApi.setToken(""); setAuthed(false); }}><LogOut size={17} strokeWidth={1.75} />Sign out</button>
      </aside>
      <main className="adm-main">
        <h1>{titles[view]}</h1>
        <p className="sub"><Activity size={14} style={{ verticalAlign: "-2px", marginRight: 6 }} />Live data from your File XStrem backend</p>
        {view === "overview" && <Overview />}
        {view === "users" && <UsersView />}
        {view === "providers" && <ProvidersView />}
        {view === "savefiles" && <SaveFilesView />}
        {view === "announcements" && <AnnouncementsView />}
        {view === "moderation" && <ModerationView />}
        {view === "health" && <HealthView />}
      </main>
    </div>
  );
}
