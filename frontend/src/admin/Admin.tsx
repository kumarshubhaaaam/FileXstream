import { Activity, BarChart3, Clapperboard, CircleDollarSign, Film, Flag, LogOut, Megaphone, Server, ToggleLeft, Users } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import Logo from "../components/Logo";
import CatalogSources from "./CatalogSources";
import BulkMovieSources from "./BulkMovieSources";
import { adminApi, ApiError } from "../lib/api";

type View = "overview" | "users" | "providers" | "catalog" | "savefiles" | "ads" | "announcements" | "moderation" | "health";
const NAV: { id: View; label: string; icon: typeof Users }[] = [
  { id: "overview", label: "Overview", icon: BarChart3 },
  { id: "users", label: "Users", icon: Users },
  { id: "providers", label: "Providers", icon: ToggleLeft },
  { id: "catalog", label: "Movies & Series", icon: Clapperboard },
  { id: "savefiles", label: "SaveFiles", icon: Film },
  { id: "ads", label: "Ads", icon: CircleDollarSign },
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

// ------------------------------------------------------------------ Popular Movies & Series
interface CatCard { id: number; kind: "movie" | "tv"; title: string; year: number; poster: string; rating: number | null; rating_src: string }
interface CatKind { items: CatCard[]; removed: CatCard[]; updated_at: number; error: string; auto_total: number }

function CatalogView() {
  const { data: c, err, reload } = useLoad<any>("/catalog");
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const [q, setQ] = useState<Record<string, string>>({ movie: "", tv: "" });
  const [found, setFound] = useState<Record<string, CatCard[]>>({ movie: [], tv: [] });
  const [editor, setEditor] = useState<{kind: "movie" | "tv"; id: number} | null>(null);
  if (err) return <p className="err">{err}</p>;
  if (!c) return <p className="sub">Loading…</p>;
  const s = c.settings;
  const run = async (key: string, fn: () => Promise<unknown>, ok = "") => {
    setBusy(key); setNote("");
    try { await fn(); if (ok) setNote(ok); reload(); } catch (e: any) { setNote(e.message || "Failed"); } finally { setBusy(""); }
  };
  const patch = (b: Record<string, unknown>) => run("settings", () => adminApi.call("PUT", "/catalog/settings", b));
  const order = (kind: string, ids: number[]) => run("order", () => adminApi.call("PUT", `/catalog/${kind}/order`, { ids }));
  const move = (kind: string, items: CatCard[], i: number, to: number) => {
    if (to < 0 || to >= items.length) return;
    const ids = items.map((x) => x.id); const [x] = ids.splice(i, 1); ids.splice(to, 0, x); order(kind, ids);
  };
  const feat: { kind: string; id: number }[] = s.featured;
  const isFeat = (k: string, id: number) => feat.some((f) => f.kind === k && f.id === id);
  const setFeat = (items: { kind: string; id: number }[]) => run("feat", () => adminApi.call("PUT", "/catalog/featured", { items }));
  const search = async (kind: string) => {
    try { setFound({ ...found, [kind]: await adminApi.call<CatCard[]>("GET", `/catalog/search?kind=${kind}&q=${encodeURIComponent(q[kind])}`) }); } catch (e: any) { setNote(e.message); }
  };
  const thumb = (p: string) => (p ? <img src={`${c.img_base}/w92${p}`} alt="" loading="lazy" style={{ width: 34, height: 51, objectFit: "cover", borderRadius: 4, background: "var(--surface-2)" }} /> : <span style={{ width: 34 }} />);
  const rate = (x: CatCard) => (x.rating ? `${x.rating_src === "imdb" ? "IMDb" : "TMDB"} ${x.rating.toFixed(1)}` : "—");

  const section = (kind: "movie" | "tv", label: string) => {
    const d: CatKind | null = c[kind];
    const on = kind === "movie" ? s.movies_enabled : s.series_enabled;
    const automatic = kind === "movie" && s.india_auto_movies;

    return (
      <div className="panel"><h2>{label}</h2>
        <div className="cell"><span className="k">Show on homepage</span><button className="switch" role="switch" aria-checked={on} aria-label={`Show ${label}`} onClick={() => patch({ [kind === "movie" ? "movies_enabled" : "series_enabled"]: !on })} /></div>
        <div className="cell"><div><div className="k">Selected titles: {d?.items.length ?? 0}</div><div className="hint">{automatic ? "Manual picks first; recent popular movies available in India fill remaining slots." : "Only titles you add are displayed."}</div></div>
          <button className="btn danger sm" disabled={!!busy || !c.configured} onClick={() => { if (window.confirm(`Clear all ${label.toLowerCase()}? Saved playback sources will be retained.`)) run("clear", () => adminApi.call("POST", "/catalog/clear", { kind }), "Section cleared"); }}>Clear all</button></div>
        <div className="pad form">
          <form className="toolbar" style={{ margin: 0 }} onSubmit={(e) => { e.preventDefault(); search(kind); }}>
            <input className="in" placeholder={`Search ${kind === "movie" ? "movie" : "series"} by title or IMDb ID (tt...)`} value={q[kind]} onChange={(e) => setQ({ ...q, [kind]: e.target.value })} />
            <button className="btn sm">Search</button>
          </form>
          {found[kind].map((x) => (
            <div key={x.id} style={{ display: "flex", gap: 10, alignItems: "center" }}>{thumb(x.poster)}<span style={{ flex: 1 }}>{x.title} <span className="sub">{x.year || ""}</span></span>
              <button className="btn ghost sm" disabled={!!busy} onClick={() => run("add", async () => { await adminApi.call("POST", `/catalog/${kind}/add`, { id: x.id }); setFound({ ...found, [kind]: [] }); setEditor({kind, id: x.id}); }, "Added to the top — set a playback source")}>Add</button></div>
          ))}
        </div>
        {!d || !d.items.length ? <div className="pad sub">{d?.error ? `Last update failed: ${d.error}` : "No selected titles. Search by title or IMDb ID to add one."}</div> : (
          <div className="tbl-wrap"><table className="t"><thead><tr><th>#</th><th /><th>Title</th><th>Rating</th><th /></tr></thead><tbody>
            {d.items.map((x, i) => (
              <tr key={x.id}><td className="mono">{i + 1}</td><td>{thumb(x.poster)}</td><td>{x.title} <span className="sub">{x.year || ""}</span></td><td className="mono">{rate(x)}</td>
                <td style={{ whiteSpace: "nowrap", textAlign: "right" }}>
                  <button className="btn ghost sm" disabled={!!busy || automatic || i === 0} onClick={() => move(kind, d.items, i, i - 1)} aria-label="Move up">↑</button>{" "}
                  <button className="btn ghost sm" disabled={!!busy || automatic || i === d.items.length - 1} onClick={() => move(kind, d.items, i, i + 1)} aria-label="Move down">↓</button>{" "}
                  <button className="btn ghost sm" disabled={!!busy || automatic || i === 0} onClick={() => move(kind, d.items, i, 0)}>Top</button>{" "}
                  <button className="btn ghost sm" disabled={!!busy || (automatic && !s.order.movie.includes(x.id)) || (!isFeat(kind, x.id) && feat.length >= 6)} onClick={() => setFeat(isFeat(kind, x.id) ? feat.filter((f) => !(f.kind === kind && f.id === x.id)) : [...feat, { kind, id: x.id }])}>{isFeat(kind, x.id) ? "Unfeature" : "Feature"}</button>{" "}
                  <button className="btn ghost sm" disabled={!!busy} onClick={() => { setEditor({kind, id: x.id}); window.scrollTo({top: 0, behavior: "smooth"}); }}>Edit source</button>{" "}
                  <button className="btn danger sm" disabled={!!busy} onClick={() => run("rm", () => adminApi.call("DELETE", `/catalog/${kind}/${x.id}`))}>Remove</button></td></tr>))}
          </tbody></table></div>)}
        {d && d.removed.length > 0 && (
          <div className="pad"><div className="label" style={{ marginBottom: 8 }}>Removed (restore manually)</div>
            {d.removed.map((x) => <div key={x.id} style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 6 }}><span style={{ flex: 1 }}>{x.title} <span className="sub">{x.year || ""}</span></span>
              <button className="btn ghost sm" disabled={!!busy} onClick={() => run("restore", () => adminApi.call("POST", `/catalog/${kind}/${x.id}/restore`))}>Restore</button></div>)}</div>)}

      </div>
    );
  };

  return (
    <>
      {editor && <CatalogSources key={`${editor.kind}:${editor.id}`} {...editor} close={() => setEditor(null)} />}
      {!c.configured && <div className="panel"><div className="pad">Set <span className="mono">TMDB_API_KEY</span> (or <span className="mono">TMDB_ACCESS_TOKEN</span>) in the server environment. Until then the Popular sections stay hidden for users.</div></div>}
      {note && <p className="meta" style={{ marginBottom: 12 }} role="status">{note}</p>}
      <div className="panel"><h2>Catalog settings</h2>
        <div className="pad sub">Catalog build: 2026-12-07.4</div>
        <div className="cell"><div><div className="k">India auto movies</div><div className="hint">Recent India-available movies ranked by TMDB popularity. Series stay manual. Playback requires an approved source.</div></div><button className="switch" role="switch" aria-checked={s.india_auto_movies} aria-label="India auto movies" disabled={!!busy || !c.configured} onClick={() => run("auto", async () => { await adminApi.call("PUT", "/catalog/settings", {india_auto_movies: !s.india_auto_movies, ...(!s.india_auto_movies ? {movies_enabled: true} : {})}); if (!s.india_auto_movies) await adminApi.call("POST", "/catalog/refresh", {kind: "movie"}); }, "Catalog mode saved")} /></div>
        {s.india_auto_movies && <><div className="cell"><span className="k">Movie limit</span><select className="in" value={s.movies_count} onChange={e => patch({movies_count: Number(e.target.value)})}>{[10,20,30,50,100].map(n => <option key={n} value={n}>{n}</option>)}</select></div><div className="cell"><span className="k">Refresh interval</span><select className="in" value={s.update_hours} onChange={e => patch({update_hours: Number(e.target.value)})}>{[6,12,24,48].map(n => <option key={n} value={n}>{n} hours</option>)}</select></div><div className="cell"><span className="k">Refresh India movies now</span><button className="btn sm" disabled={!!busy} onClick={() => run("refresh", () => adminApi.call("POST", "/catalog/refresh", {kind: "movie"}), "Movies refreshed")}>Refresh now</button></div></>}
        <div className="cell"><div><div className="k">Clear both sections</div><div className="hint">Remove all selected movies, series and featured titles. Saved playback sources are retained.</div></div>
          <button className="btn danger sm" disabled={!!busy || !c.configured} onClick={() => { if (window.confirm("Clear all movies and series?")) run("clear", () => adminApi.call("POST", "/catalog/clear", { kind: "all" }), "Catalog cleared"); }}>Clear all</button></div>
        <div className="cell"><span className="k">Rating source</span><span className={`pill ${c.imdb_ratings ? "ok" : ""}`}>{c.imdb_ratings ? "IMDb (OMDb key set)" : "TMDB score (set OMDB_API_KEY for IMDb)"}</span></div>
      </div>
      <BulkMovieSources onSaved={reload} />
      <div className="panel"><h2>Featured</h2>
        <div className="cell"><span className="k">Show featured row on homepage</span><button className="switch" role="switch" aria-checked={s.featured_enabled} aria-label="Featured row" onClick={() => patch({ featured_enabled: !s.featured_enabled })} /></div>
        {c.featured.length ? c.featured.map((x: CatCard) => <div className="cell" key={`${x.kind}${x.id}`}><span>{x.title} <span className="sub">{x.kind === "tv" ? "Series" : "Movie"} · {x.year || ""}</span></span>
          <button className="btn ghost sm" disabled={!!busy} onClick={() => setFeat(feat.filter((f) => !(f.kind === x.kind && f.id === x.id)))}>Remove</button></div>) : <div className="pad sub">No featured titles. Use “Feature” in a list below (up to 6).</div>}
      </div>
      {section("movie", "Popular Movies")}
      {section("tv", "Popular Series")}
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
  const [key, setKey] = useState("");
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  if (!c) return <p className="sub">Loading…</p>;
  const run = async (fn: () => Promise<unknown>, okText: string) => {
    setBusy(true); setNote(null);
    try { await fn(); setNote({ ok: true, text: okText }); } catch (e) { setNote({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); reload(); }
  };
  const save = () => run(async () => { await adminApi.call("PUT", "/savefiles/config", { api_key: key }); setKey(""); }, "API key saved");
  const test = () => run(async () => { const r = await adminApi.call<{ ok: boolean; message: string }>("POST", "/savefiles/test"); if (!r.ok) throw new Error(r.message); }, "Connected");
  const remove = () => { if (confirm("Remove the saved API key?")) run(() => adminApi.call("PUT", "/savefiles/config", { clear_key: true }), "API key removed"); };
  const st = c.status ?? {};
  return (
    <>
      {note && <p className={note.ok ? "sub" : "err"}>{note.text}</p>}
      <div className="panel"><h2>SaveFiles API</h2>
        <div className="cell"><span className="k">Status</span>
          <span><span className={`pill ${st.state === "ok" ? "ok" : st.state === "error" ? "bad" : ""}`}>{st.state === "ok" ? "Connected" : st.state === "error" ? "Error" : "Not tested"}</span>
            {st.state === "error" && st.message && <span className="hint" style={{ marginLeft: 8 }}>{st.message}</span>}</span></div>
        <div className="cell"><span className="k">Last checked</span><span className="mono">{when(st.at)}</span></div>
        <div className="cell"><span className="k">Saved key</span><span className="mono">{c.api_key_masked || "none"}{c.key_source === "env" ? " (server environment)" : ""}</span></div>
        <div className="pad form">
          <input className="in" type="password" autoComplete="off" placeholder="Paste your SaveFiles API key" value={key} onChange={(e) => setKey(e.target.value)} maxLength={256} />
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="btn sm" disabled={busy || !key} onClick={save}>Save key</button>
            <button className="btn ghost sm" disabled={busy} onClick={test}>Test connection</button>
            {c.key_source === "admin" && <button className="btn danger sm" disabled={busy} onClick={remove}>Remove key</button>}
          </div></div></div>
    </>
  );
}

function AdsView() {
  const { data, reload } = useLoad<any>("/ads");
  const [f, setF] = useState<any>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data && !f) setF({ ...data.config }); }, [data, f]);
  if (!data || !f) return <p className="sub">Loading…</p>;
  const set = (k: string, v: unknown) => setF((x: any) => ({ ...x, [k]: v }));
  const save = async (patch: Record<string, unknown> = {}) => {
    setBusy(true); setNote(null);
    const body = { ...f, ...patch };
    try { await adminApi.call("PUT", "/ads", { ...body, videos_per_ad: Number(body.videos_per_ad), timeout_s: Number(body.timeout_s) }); setF(body); setNote({ ok: true, text: "Saved. Live for users within a few seconds." }); }
    catch (e) { setNote({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); reload(); }
  };
  const w = data.stats.week, t = data.stats.today, cap = data.cap ?? 5;
  const pb = data.postback as { url: string; needs_public_url: boolean };
  const tp = data.tads_postback as { url: string; needs_public_url: boolean };
  const copy = async (url: string, where: string) => {
    try { await navigator.clipboard.writeText(url); setNote({ ok: true, text: `URL copied. Paste it in ${where}.` }); }
    catch { setNote({ ok: false, text: "Copy failed. Long-press the field and copy it manually." }); }
  };
  const rotate = async (path: string, where: string) => {
    if (!confirm("Create a new secret? The old URL stops working until you paste the new one.")) return;
    setBusy(true);
    try { await adminApi.call("POST", path); setNote({ ok: true, text: `New URL created. Paste it in ${where} now.` }); }
    catch (e) { setNote({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); reload(); }
  };
  const Switch = ({ label, k, saveNow }: { label: string; k: string; saveNow?: boolean }) => (
    <div className="cell" style={saveNow ? undefined : { padding: 0 }}><span className="k">{label}</span>
      <button className="switch" role="switch" aria-checked={!!f[k]} aria-label={label} disabled={busy} onClick={() => (saveNow ? save({ [k]: !f[k] }) : set(k, !f[k]))} /></div>
  );
  return (
    <>
      {note && <p className={note.ok ? "sub" : "err"}>{note.text}</p>}
      <div className="panel"><h2>Ads (master switch)</h2>
        <Switch label="Ads enabled" k="enabled" saveNow />
        <div className="pad form">
          <label className="hint">Free videos unlocked by one ad (button says "Watch 1 ad to unlock N videos")</label>
          <input className="in" type="number" min={1} max={50} value={f.videos_per_ad} onChange={(e) => set("videos_per_ad", e.target.value)} />
          <label className="hint">Give up if the ad takes longer than (seconds). Nothing is unlocked if the ad fails.</label>
          <input className="in" type="number" min={10} max={120} value={f.timeout_s} onChange={(e) => set("timeout_s", e.target.value)} />
          <p className="hint">Rotation is automatic: Monetag → Tads → Monetag → … Each user can watch at most <b>{cap} Monetag + {cap} Tads ads in any 24 hours</b> ({cap * 2} in total). This limit is fixed on the server. If one network has no ad, the other is tried; when both are used up the unlock button shows when the next ad opens. If only one network is on, only that one is used (max {cap} per 24 h).</p>
          <div style={{ display: "flex", gap: 8 }}><button className="btn sm" disabled={busy} onClick={() => save()}>Save settings</button></div>
        </div>
      </div>
      <div className="panel"><h2>Monetag Telegram Mini App ads</h2>
        <Switch label="Monetag on" k="monetag_enabled" saveNow />
        <div className="pad form">
          <label className="hint">Zone ID (Monetag dashboard → your Telegram Mini App → Rewarded Interstitial zone)</label>
          <input className="in" inputMode="numeric" placeholder="e.g. 1234567" value={f.zone_id} onChange={(e) => set("zone_id", e.target.value.trim())} maxLength={12} />
          <label className="hint">Ad format</label>
          <select className="in" value={f.format} onChange={(e) => set("format", e.target.value)}>
            <option value="interstitial">Rewarded Interstitial (in-app, recommended)</option>
            <option value="pop">Rewarded Popup (opens advertiser page)</option>
          </select>
          <Switch label="Unlock only after Monetag confirms a paid view (needs the postback below)" k="strict" />
          <div style={{ display: "flex", gap: 8 }}><button className="btn sm" disabled={busy} onClick={() => save()}>Save settings</button></div>
        </div>
      </div>
      <div className="panel"><h2>Monetag postback</h2>
        <div className="pad form">
          {pb.needs_public_url
            ? <p className="err">Set PUBLIC_URL in your server environment first, then reload this page.</p>
            : <>
              <label className="hint">Paste this in Monetag → your Mini App → Postbacks (Rewarded Interstitial zone). It keeps the secret, so don't share it.</label>
              <input className="in mono" readOnly value={pb.url} onFocus={(e) => e.currentTarget.select()} />
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn sm" disabled={busy} onClick={() => copy(pb.url, "Monetag → Postbacks")}>Copy URL</button>
                <button className="btn danger sm" disabled={busy} onClick={() => rotate("/ads/postback-key", "Monetag")}>New secret</button>
              </div>
            </>}
          <p className="hint">Monetag calls this URL from its server after every ad. It gives you verified views, paid (valued) views and estimated earnings below, and these can't be faked from the app.</p>
        </div>
      </div>
      <div className="panel"><h2>Tads.me ads (fullscreen, rewarded)</h2>
        <Switch label="Tads on" k="tads_enabled" saveNow />
        <div className="pad form">
          <label className="hint">Widget ID (tads.me → Publisher → Widgets → #ID). Create a <b>Fullscreen</b> widget and link it to this Mini App's domain.</label>
          <input className="in" inputMode="numeric" placeholder="e.g. 123456" value={f.tads_widget_id} onChange={(e) => set("tads_widget_id", e.target.value.trim())} maxLength={12} />
          <Switch label="Unlock only after Tads' webhook confirms the view (recommended, needs the webhook below)" k="tads_strict" />
          <Switch label="Test mode (debug): no real ads, no earnings. Turn off for production" k="tads_debug" />
          <div style={{ display: "flex", gap: 8 }}><button className="btn sm" disabled={busy} onClick={() => save()}>Save settings</button></div>
        </div>
      </div>
      <div className="panel"><h2>Tads webhook</h2>
        <div className="pad form">
          {tp.needs_public_url
            ? <p className="err">Set PUBLIC_URL in your server environment first, then reload this page.</p>
            : <>
              <label className="hint">Paste this as the <b>Webhook URL</b> when you create / edit your Tads widget. It keeps the secret, so don't share it.</label>
              <input className="in mono" readOnly value={tp.url} onFocus={(e) => e.currentTarget.select()} />
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn sm" disabled={busy} onClick={() => copy(tp.url, "your Tads widget → Webhook URL")}>Copy URL</button>
                <button className="btn danger sm" disabled={busy} onClick={() => rotate("/ads/tads-key", "your Tads widget")}>New secret</button>
              </div>
            </>}
          <p className="hint">Tads sends the user's Telegram ID and the widget ID to this URL when a fullscreen ad was viewed. The server ties it to that user's open Tads attempt, so with the switch above on, a faked "ad watched" from the browser unlocks nothing. Tads sends no signature, so the secret in the URL is the protection.</p>
          {f.tads_enabled && f.tads_strict && !w.tads_wh_views && w.tads_completed > 0 && <p className="err">Tads ads are being watched but no webhook arrived. Users will not get free videos until the Webhook URL is set in your Tads widget (or turn the confirmation switch off).</p>}
        </div>
      </div>
      <div className="panel"><h2>Results</h2>
        {[["Today", t], ["Last 7 days", w]].map(([label, x]: any) => (
          <div key={label}>
            <div className="cell"><span className="k">{label} · Monetag in app</span>
              <span className="mono">{x.requested} requested · {x.completed} watched · {x.failed} failed · {x.skipped} skipped{x.completion_rate !== null ? ` · ${x.completion_rate}% completed` : ""}</span></div>
            <div className="cell"><span className="k">{label} · Monetag confirmed</span>
              <span className="mono">{x.pb_impressions} views · {x.pb_valued} paid · {x.pb_not_valued} unpaid · {x.pb_clicks} clicks{x.valued_rate !== null ? ` · ${x.valued_rate}% paid` : ""} · ≈${Number(x.pb_revenue).toFixed(4)}</span></div>
            <div className="cell"><span className="k">{label} · Tads in app</span>
              <span className="mono">{x.tads_requested} requested · {x.tads_completed} watched · {x.tads_failed} failed · {x.tads_skipped} skipped{x.tads_completion_rate !== null ? ` · ${x.tads_completion_rate}% completed` : ""}</span></div>
            <div className="cell"><span className="k">{label} · Tads webhook</span>
              <span className="mono">{x.tads_wh_views} views · {x.tads_wh_matched} matched · {x.tads_wh_unmatched} unmatched</span></div>
          </div>))}
        {(w.pb_unmatched > 0 || w.pb_mismatch > 0) && <div className="pad"><p className="hint">{w.pb_unmatched} Monetag postbacks had an unknown ymid and {w.pb_mismatch} belonged to a different user. They were ignored.</p></div>}
        {!w.pb_impressions && w.completed > 0 && <div className="pad"><p className="err">Monetag ads are being watched but Monetag has not confirmed any. Check that the postback URL above is pasted in Monetag.</p></div>}
        <div className="pad"><p className="hint">Earnings shown are Monetag's estimate; your Monetag and Tads dashboards are the final numbers. Users must tap the unlock button to see an ad; ads never start by themselves.</p></div>
      </div>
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
      <div className="wordmark" style={{ marginBottom: 18 }}><Logo size={40} />File XStream <i>Admin</i></div>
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
  const titles: Record<View, string> = { overview: "Overview", users: "Users", providers: "Providers & maintenance", catalog: "Popular Movies & Series", savefiles: "SaveFiles", ads: "Ads (Monetag + Tads)", announcements: "Announcements", moderation: "Moderation", health: "Server health" };
  return (
    <div className="adm">
      <aside className="adm-side">
        <div className="wordmark"><Logo size={32} />File XStream</div>
        {NAV.map(({ id, label, icon: I }) => <button key={id} className="adm-nav" aria-current={view === id ? "page" : undefined} onClick={() => setView(id)}><I size={17} strokeWidth={1.75} />{label}</button>)}
        <div style={{ flex: 1 }} />
        <button className="adm-nav" onClick={() => { adminApi.setToken(""); setAuthed(false); }}><LogOut size={17} strokeWidth={1.75} />Sign out</button>
      </aside>
      <main className="adm-main">
        <h1>{titles[view]}</h1>
        <p className="sub"><Activity size={14} style={{ verticalAlign: "-2px", marginRight: 6 }} />Live data from your File XStream backend</p>
        {view === "overview" && <Overview />}
        {view === "users" && <UsersView />}
        {view === "providers" && <ProvidersView />}
        {view === "catalog" && <CatalogView />}
        {view === "savefiles" && <SaveFilesView />}
        {view === "ads" && <AdsView />}
        {view === "announcements" && <AnnouncementsView />}
        {view === "moderation" && <ModerationView />}
        {view === "health" && <HealthView />}
      </main>
    </div>
  );
}
