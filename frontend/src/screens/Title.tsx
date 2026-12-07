import { Bookmark, Check, ChevronDown, ChevronLeft, Clapperboard, Play, UserRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorBox, LazyImg, Rating, Sorry } from "../components/media";
import { Sheet } from "../components/ui";
import { api, ApiError } from "../lib/api";
import { epCode, fmtDate, fmtRuntime, fmtTime, img, kindLabel } from "../lib/format";
import { tg } from "../lib/tg";
import type { Episode, EpisodeQueue, MediaKind, PlayMeta, SeasonData, TitleDetail } from "../lib/types";
import "./discover.css";

interface Props {
  kind: MediaKind;
  id: number;
  tick: number;                      // bumps when the player closes, so progress is re-read
  nowUrl?: string;                   // link playing right now (highlights its episode)
  saved: boolean;
  onToggleSave: (d: TitleDetail) => void;
  onPlay: (url: string, meta: PlayMeta, queue?: EpisodeQueue) => void;
  onClose: () => void;
}

const msg = (e: unknown, d: string) => (e instanceof ApiError ? e.message : d);

function epState(e: Episode): string {
  if (!e.aired) return e.air_date ? `Coming ${fmtDate(e.air_date)}` : "Not aired yet";
  if (e.finished) return "Watched";
  if (e.duration > 0 && e.position > 5) return `${fmtTime(Math.max(0, e.duration - e.position))} left`;
  return e.started ? "Started" : "";
}

export default function Title({ kind, id, tick, nowUrl, saved, onToggleSave, onPlay, onClose }: Props) {
  const [d, setD] = useState<TitleDetail | null>(null);
  const [err, setErr] = useState("");
  const [season, setSeason] = useState<number | null>(null);
  const [seasons, setSeasons] = useState<Record<number, SeasonData>>({});
  const [serr, setSerr] = useState("");
  const [pick, setPick] = useState(false);
  const [more, setMore] = useState(false);
  const picked = useRef(false);

  const loadTitle = useCallback(async () => {
    setErr("");
    try { setD(await api.discoverTitle(kind, id)); } catch (e) { setErr(msg(e, "Couldn't load this title.")); }
  }, [kind, id]);

  useEffect(() => { void loadTitle(); }, [loadTitle, tick]);

  // first season to show: the one being resumed, else the first
  useEffect(() => {
    if (!d || kind !== "tv" || picked.current) return;
    const s = d.play.resume?.season ?? d.play.start?.season ?? d.seasons?.find((x) => x.number > 0)?.number ?? d.seasons?.[0]?.number ?? null;
    if (s !== null) { picked.current = true; setSeason(s); }
  }, [d, kind]);

  const loadSeason = useCallback(async (n: number) => {
    setSerr("");
    try { const s = await api.discoverSeason(id, n); setSeasons((cur) => ({ ...cur, [n]: s })); } catch (e) { setSerr(msg(e, "Couldn't load the episodes.")); }
  }, [id]);

  useEffect(() => { if (season !== null) void loadSeason(season); }, [season, loadSeason, tick]);

  const base = d?.img_base ?? "";
  const cur = season !== null ? seasons[season] : undefined;

  const queueFor = (eps: Episode[], s: number): EpisodeQueue | undefined =>
    d ? { tvId: d.id, seriesTitle: d.title, seasons: d.seasons ?? [], season: s, episodes: eps, poster: d.poster } : undefined;
  const metaFor = (e: Episode): PlayMeta => ({
    title: `${d?.title ?? ""} · ${epCode(season ?? 0, e.number)}${e.name && e.name !== `Episode ${e.number}` ? ` · ${e.name}` : ""}`,
    thumbnail: img(base, e.still, "w300") || img(base, d?.backdrop || d?.poster || "", "w780"),
  });

  const playEpisode = (e: Episode, s: number, eps: Episode[]) => {
    if (!e.playable) return;
    tg.haptic("light");
    onPlay(e.url, { ...metaFor(e), title: `${d?.title ?? ""} · ${epCode(s, e.number)}${e.name && e.name !== `Episode ${e.number}` ? ` · ${e.name}` : ""}` }, queueFor(eps, s));
  };

  // the main button: Watch Now (movie) · Watch S01E01 / Resume S01E02 / Next S02E01 (series)
  const main = (() => {
    if (!d) return null;
    const p = d.play;
    if (d.release_pending) return { label: "Release Date Pending", disabled: true, run: () => {} };
    if (d.upcoming) return { label: "Coming Soon", disabled: true, run: () => {} };
    if (!p.available) return { label: "Watch Now", disabled: true, run: () => {} };
    if (kind === "movie") {
      const pr = p.progress;
      const resume = !!pr && pr.started && !pr.finished && pr.position > 5;
      return { label: resume ? "Resume" : "Watch Now", disabled: false, run: () => onPlay(p.url ?? "", { title: d.title, thumbnail: img(base, d.backdrop || d.poster, "w780") }) };
    }
    const t = p.resume ?? p.start;
    if (!t) return { label: "Watch Now", disabled: true, run: () => {} };
    const code = epCode(t.season, t.episode);
    const label = p.resume ? (p.resume.after_finished ? `Next ${code}` : `Resume ${code}`) : `Watch ${code}`;
    return {
      label, disabled: false,
      run: async () => {
        // load the episode's season first so Next / Previous know their neighbours and the title carries the episode name
        let sd = seasons[t.season];
        if (!sd) { try { sd = await api.discoverSeason(d.id, t.season); setSeasons((c) => ({ ...c, [t.season]: sd! })); } catch (e) { setSerr(msg(e, "Couldn't load the episodes.")); return; } }
        const ep = sd.episodes.find((x) => x.number === t.episode);
        if (!ep || !ep.playable) { setSerr(ep && !ep.aired ? "That episode hasn't aired yet." : "That episode isn't available."); return; }
        setSeason(t.season);
        onPlay(ep.url, { title: `${d.title} · ${code}${ep.name ? ` · ${ep.name}` : ""}`, thumbnail: img(base, ep.still, "w300") || img(base, d.backdrop || d.poster, "w780") }, queueFor(sd.episodes, t.season));
      },
    };
  })();

  return (
    <div className="layer title" role="dialog" aria-label={d?.title ?? "Title"}>
      <div className="layer-in">
        <div className="ti-hero">
          {d && <LazyImg src={img(base, d.backdrop || d.poster, d.backdrop ? "w780" : "w500")} alt="" />}
          {!d && !err && <div className="skel" style={{ position: "absolute", inset: 0, borderRadius: 0 }} />}
          <button className="ti-back" onClick={onClose} aria-label="Back"><ChevronLeft size={24} strokeWidth={1.75} /></button>
        </div>

        {err && <div style={{ marginTop: 24 }}><ErrorBox text={err} onRetry={loadTitle} /></div>}

        {!d && !err && (
          <div className="ti-head"><div className="ti-poster"><div className="poster skel" /></div><div style={{ flex: 1 }}><div className="skel" style={{ height: 20, width: "80%" }} /><div className="skel" style={{ height: 12, width: "50%", marginTop: 12 }} /></div></div>
        )}

        {d && (
          <>
            <div className="ti-head">
              <div className="ti-poster"><div className="poster"><Clapperboard size={22} strokeWidth={1.5} className="ph" /><LazyImg src={img(base, d.poster, "w342")} srcSet={`${img(base, d.poster, "w185")} 185w, ${img(base, d.poster, "w342")} 342w, ${img(base, d.poster, "w500")} 500w`} sizes="128px" /></div></div>
              <div style={{ minWidth: 0, paddingBottom: 2 }}>
                <h1 className="h-title">{d.title}</h1>
                <div className="ti-sub">
                  <span>{kindLabel(d.kind)}</span>
                  {d.year > 0 && <span>{d.year}</span>}
                  {d.runtime > 0 && <span>{fmtRuntime(d.runtime)}{kind === "tv" ? " / ep" : ""}</span>}
                  {kind === "tv" && !!d.season_count && <span>{d.season_count} season{d.season_count === 1 ? "" : "s"}</span>}
                  <Rating value={d.rating} src={d.rating_src} />
                </div>
              </div>
            </div>

            {d.genres.length > 0 && <div className="ti-genres">{d.genres.join(" · ")}</div>}

            <div className="ti-actions">
              <button className="btn" disabled={!main || main.disabled} onClick={() => main?.run()}><Play size={17} strokeWidth={2} fill="currentColor" />{main?.label}</button>
              <button className="btn ghost save" onClick={() => onToggleSave(d)} aria-label={saved ? "Remove from Saved" : "Save"} aria-pressed={saved}><Bookmark size={19} strokeWidth={1.75} fill={saved ? "currentColor" : "none"} /></button>
            </div>
            {d.release_pending ? <div className="sub" style={{ marginTop: 12 }}>Release date is not confirmed yet.</div> : d.upcoming ? <div className="sub" style={{ marginTop: 12 }}>Coming soon{fmtDate(d.date) ? ` · Scheduled release: ${fmtDate(d.date)}` : " · Release date to be announced"}</div> : !d.play.available && <Sorry name={d.title} />}

            {d.tagline && <p className="ti-tag">{d.tagline}</p>}
            {d.overview && (
              <>
                <p className={`ti-over${more ? "" : " clamp"}`}>{d.overview}</p>
                {d.overview.length > 220 && <button className="link-btn" style={{ marginTop: 6 }} onClick={() => setMore(!more)}>{more ? "Less" : "More"}</button>}
              </>
            )}

            {!!d.cast?.length && <section className="ti-cast" aria-label="Cast">
              <h2 className="h-section">Cast</h2>
              <div className="rail ti-cast-rail" role="list">
                {d.cast.map(person => <div className="ti-cast-card" role="listitem" key={person.id}>
                  <div className="ti-cast-photo"><UserRound size={30} strokeWidth={1.3} aria-hidden="true" />
                    <LazyImg src={img(base, person.profile, "w185")} />
                  </div>
                  <div className="ti-cast-name">{person.name}</div>
                  {person.character && <div className="ti-cast-role">{person.character}</div>}
                </div>)}
              </div>
            </section>}

            {kind === "tv" && d.seasons && d.seasons.length > 0 && (
              <>
                <div className="ep-head">
                  <h2 className="h-section">Episodes</h2>
                  <button className="chip-btn" onClick={() => setPick(true)} aria-haspopup="dialog">{d.seasons.find((s) => s.number === season)?.name ?? "Season"}<ChevronDown size={15} strokeWidth={1.75} /></button>
                </div>
                {serr && <ErrorBox text={serr} onRetry={() => season !== null && loadSeason(season)} />}
                {!serr && !cur && (
                  <div aria-hidden>{[0, 1, 2].map((i) => <div className="ep-row" key={i}><div className="ep-th skel" /><div className="ep-body"><div className="skel" style={{ height: 12, width: "80%" }} /><div className="skel" style={{ height: 10, width: "45%", marginTop: 9 }} /></div></div>)}</div>
                )}
                {cur && !cur.available && <Sorry name={d?.title} compact />}
                {cur && cur.episodes.length === 0 && <p className="ti-note">No episodes are listed for this season yet.</p>}
                {cur && cur.episodes.map((e) => {
                  const pct = e.duration > 0 && e.position > 0 ? Math.min(100, (e.position / e.duration) * 100) : 0;
                  const st = epState(e);
                  return (
                    <button key={e.number} className={`ep-row${e.playable ? "" : " dim"}${nowUrl && nowUrl === e.url ? " now" : ""}`} disabled={!e.playable} onClick={() => playEpisode(e, cur.number, cur.episodes)}
                      aria-label={`${e.playable ? "Play" : "Unavailable:"} episode ${e.number}, ${e.name}`}>
                      <div className="ep-th">
                        <Clapperboard size={18} strokeWidth={1.5} />
                        <LazyImg src={img(base, e.still, "w300")} srcSet={`${img(base, e.still, "w185")} 185w, ${img(base, e.still, "w300")} 300w`} sizes="124px" />
                        {e.runtime > 0 && <span className="badge">{fmtRuntime(e.runtime)}</span>}
                        {pct > 0 && !e.finished && <div className="progress"><span style={{ width: `${pct}%` }} /></div>}
                      </div>
                      <div className="ep-body">
                        <div className="t clamp2">{e.number}. {e.name}</div>
                        <div className="meta">{[e.aired ? fmtDate(e.air_date) : "", ].filter(Boolean).join("")}{st && <>{e.aired && e.air_date ? " · " : ""}<span className="ep-state">{e.finished && <Check size={12} strokeWidth={2.25} />}{st}</span></>}</div>
                        {e.overview && <div className="ov">{e.overview}</div>}
                      </div>
                    </button>
                  );
                })}
              </>
            )}
          </>
        )}
      </div>

      {pick && d?.seasons && (
        <Sheet title="Season" onClose={() => setPick(false)}>
          {d.seasons.map((s) => (
            <button key={s.number} className="opt" onClick={() => { tg.haptic("select"); setSeason(s.number); setPick(false); }}>
              <span>{s.name}<span className="meta"> · {s.episodes} episode{s.episodes === 1 ? "" : "s"}{s.year ? ` · ${s.year}` : ""}</span></span>
              {s.number === season && <Check size={18} strokeWidth={2} />}
            </button>
          ))}
        </Sheet>
      )}
    </div>
  );
}
