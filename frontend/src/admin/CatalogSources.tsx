import { useEffect, useState } from "react";
import { adminApi } from "../lib/api";

type Mode = "stream" | "embed" | "disabled";
type Entry = { mode: Mode; url: string };
type SourceData = { title: string; imdb_id: string; manual: boolean; seasons: {number: number; name: string}[]; links: Record<string, Entry>; licensed_source?: Entry | null };
type Ep = { number: number; name: string };

export default function CatalogSources({ kind, id, close }: {kind: "movie" | "tv"; id: number; close: () => void}) {
  const path = `/catalog/${kind}/${id}/sources`;
  const [data, setData] = useState<SourceData | null>(null);
  const [season, setSeason] = useState<number | null>(null);
  const [episodes, setEpisodes] = useState<Ep[]>([]);
  const [episode, setEpisode] = useState<number | null>(null);
  const [mode, setMode] = useState<Mode>("stream");
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let live = true;
    adminApi.call<SourceData>("GET", path).then(d => { if (!live) return; setData(d); setSeason(d.seasons.find(s => s.number > 0)?.number ?? d.seasons[0]?.number ?? null); }).catch(e => { if (live) setNote(e.message); });
    return () => { live = false; };
  }, [path]);
  useEffect(() => {
    if (kind !== "tv" || season === null) return;
    let live = true;
    setEpisodes([]); setEpisode(null); setNote("");
    adminApi.call<{episodes: Ep[]}>("GET", `${path}/season/${season}`).then(d => { if (!live) return; setEpisodes(d.episodes); setEpisode(d.episodes[0]?.number ?? null); }).catch(e => { if (live) setNote(e.message); });
    return () => { live = false; };
  }, [kind, season, path]);
  const key = kind === "movie" ? "movie" : `s${season}e${episode}`;
  useEffect(() => { const entry = data?.links[key] ?? (kind === "movie" ? data?.licensed_source : null); setMode(entry?.mode ?? "stream"); setUrl(entry?.url ?? ""); }, [data, key, kind]);
  const save = async () => {
    if (!data || (kind === "tv" && episode === null)) return;
    setSaving(true); setNote("");
    try {
      const value = mode === "disabled" ? "" : url.trim();
      await adminApi.call("PUT", path, {mode, url: value, season: season ?? 0, episode: episode ?? 0});
      setData({...data, manual: true, links: {...data.links, [key]: {mode, url: value}}});
      setNote("Source saved. Changes are live for new playback requests.");
    } catch (e: any) { setNote(e.message || "Could not save source"); }
    finally { setSaving(false); }
  };
  return <div className="panel"><h2>Playback sources {data ? `· ${data.title}` : ""}</h2><div className="pad form">
    <button className="btn ghost sm" onClick={close}>Close editor</button>
    {data && <>
      <div className="hint">IMDb: {data.imdb_id || "Not listed"} · {data.manual ? "Manual sources" : "Existing default source"}</div>
      {kind === "movie" && data.licensed_source && !data.links.movie && <div className="hint">Matched from licensed catalog. Saving here overrides the imported source.</div>}
      <div className="hint">Only enter media you have permission to stream or embed. Saving switches this title to manual-only; episodes without a saved link will be unavailable.</div>
      {kind === "tv" && <><label>Season<select className="in" disabled={saving} value={season ?? ""} onChange={e => setSeason(Number(e.target.value))}>{data.seasons.map(s => <option key={s.number} value={s.number}>{s.name}</option>)}</select></label>
        <label>Episode<select className="in" disabled={saving || !episodes.length} value={episode ?? ""} onChange={e => setEpisode(Number(e.target.value))}>{episodes.map(e => <option key={e.number} value={e.number}>{e.number}. {e.name}{data.links[`s${season}e${e.number}`]?.url ? " ✓" : ""}</option>)}</select></label></>}
      <label>Playback mode<select className="in" disabled={saving} value={mode} onChange={e => setMode(e.target.value as Mode)}><option value="stream">Direct stream</option><option value="embed">Embedded player</option><option value="disabled">Unavailable / remove link</option></select></label>
      {mode !== "disabled" && <label>{mode === "embed" ? "Approved embed URL" : "Direct media URL"}<input className="in" disabled={saving} type="url" placeholder="https://…" value={url} onChange={e => setUrl(e.target.value)} /></label>}
      <button className="btn" disabled={saving || (kind === "tv" && episode === null) || (mode !== "disabled" && !url.trim())} onClick={save}>{saving ? "Saving…" : "Save source"}</button>
    </>}
    {note && <div role="status" className="hint">{note}</div>}
  </div></div>;
}
