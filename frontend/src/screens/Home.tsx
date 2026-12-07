import { ClipboardPaste, Link2, Lock, Play, ChevronRight, ChevronLeft, Info } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { ErrorBox, LazyImg, PosterCard, PosterSkeletons, Rating } from "../components/media";
import { SkeletonRail, VideoCard } from "../components/ui";
import { fmtWait, img, isUrl, kindLabel } from "../lib/format";
import { tg } from "../lib/tg";
import type { AdStatus, AppConfig, FeaturedCard, HomeCatalog, MediaCard, CatalogSection, Me, VideoItem } from "../lib/types";
import "./discover.css";

interface Props {
  me: Me | null;
  config: AppConfig | null;
  credits: number;
  unlocking: boolean;
  adStatus: AdStatus | null;
  onUnlock: () => void;
  history: VideoItem[] | null;
  catalog: HomeCatalog | null;
  catalogError: string;
  onRetryCatalog: () => void;
  initialUrl: string;
  busy: boolean;
  onStream: (url: string) => void;
  onOpen: (v: VideoItem) => void;
  onOpenTitle: (c: Pick<MediaCard, "kind" | "id">) => void;
  onSeeAll: (kind: CatalogSection) => void;
  goto: (tab: "history" | "saved" | "profile") => void;
  toast: (m: string) => void;
}

export function Avatar({ me, large }: { me: Me | null; large?: boolean }) {
  const initial = (me?.first_name || "?").slice(0, 1).toUpperCase();
  return <div className={`avatar${large ? " lg" : ""}`}>{me?.photo_url ? <img src={me.photo_url} alt="" referrerPolicy="no-referrer" /> : initial}</div>;
}

/** Continue Watching: partly watched videos, plus the latest HDPlay4u title/episode per series (embeds report no position). */
function continueList(history: VideoItem[] | null): VideoItem[] {
  const seen = new Set<string>();
  const out: VideoItem[] = [];
  for (const h of history ?? []) {
    if (h.finished) continue;
    const embed = h.provider === "hdplay4u";
    if (!embed && (h.position ?? 0) <= 5) continue;
    const id = embed ? /(tt\d{7,10})/.exec(h.url)?.[1] : undefined;
    if (id) { if (seen.has(id)) continue; seen.add(id); } // one card per series: its latest episode
    out.push(h);
    if (out.length >= 8) break;
  }
  return out;
}

function Rail({ title, kind, items, base, total, onOpenTitle, onSeeAll }: {
  title: string; kind: CatalogSection; items: MediaCard[]; base: string; total: number;
  onOpenTitle: Props["onOpenTitle"]; onSeeAll: Props["onSeeAll"];
}) {
  const railRef = useRef<HTMLDivElement>(null);
  const step = (direction: number) => { const rail = railRef.current; if (rail) rail.scrollBy({left: direction * rail.clientWidth * .85, behavior: "smooth"}); };
  const description = kind === "movie" ? "Explore your selected films" : kind === "upcoming" ? "Discover what is coming next" : "Explore your selected television series";
  return (
    <section className="section cinema-rail">
      <div className="section-head"><div><h2 className="h-section">{title} <span className="rail-count">{total}</span></h2><p className="rail-description">{description}</p></div><button className="link-btn" onClick={() => onSeeAll(kind)}>See all <ChevronRight size={14}/></button></div>
      <div className="rail" ref={railRef}>{items.map((c) => <PosterCard key={c.id} c={c} base={base} onOpen={onOpenTitle} />)}</div>
      <div className="rail-arrows"><button onClick={() => step(-1)} aria-label={`Previous ${title}`}><ChevronLeft size={21}/></button><button onClick={() => step(1)} aria-label={`Next ${title}`}><ChevronRight size={21}/></button></div>
    </section>
  );
}

function Featured({ items, base, onOpen }: { items: FeaturedCard[]; base: string; onOpen: Props["onOpenTitle"] }) {
  const [selected, setSelected] = useState(0);
  const f = items[selected % items.length];
  if (!f) return null;
  return <section className="spotlight" aria-label="Featured titles">
    <div className="spotlight-art"><LazyImg key={`${f.kind}:${f.id}`} src={img(base, f.backdrop || f.poster, f.backdrop ? "w1280" : "w500")} alt="" /></div>
    <div className="spotlight-content">
      <div className="spotlight-kicker"><span>Featured {kindLabel(f.kind)}</span><Rating value={f.rating} src={f.rating_src} /></div>
      <h1>{f.title}</h1>
      <div className="spotlight-meta">{[f.year || "", kindLabel(f.kind)].filter(Boolean).join(" · ")}</div>
      {f.overview && <p>{f.overview}</p>}
      <div className="spotlight-actions"><button className="spotlight-action" onClick={() => onOpen(f)}><Info size={18}/> View details <ChevronRight size={18}/></button></div>
      {items.length > 1 && <div className="spotlight-dots" aria-label="Featured selection">{items.map((item, i) => <button key={`${item.kind}:${item.id}`} aria-label={`Show ${item.title}`} aria-pressed={i === selected % items.length} onClick={() => setSelected(i)} />)}</div>}
    </div>
  </section>;
}

export default function Home({ config, credits, unlocking, adStatus, onUnlock, history, catalog, catalogError, onRetryCatalog, initialUrl, busy, onStream, onOpen, onOpenTitle, onSeeAll, goto, toast }: Props) {
  const [url, setUrl] = useState(initialUrl);
  const cont = useMemo(() => continueList(history), [history]);
  const base = config?.discover?.img_base ?? "";
  const wantMovies = !!config?.discover?.movies, wantSeries = !!config?.discover?.series;
  const failed = !!catalogError || !!catalog?.error;

  const paste = async () => {
    tg.haptic("light");
    const t = (await tg.readClipboard()).trim();
    if (!t) return toast("Clipboard is empty or unavailable");
    setUrl(t);
    if (!isUrl(t)) toast("That doesn't look like a link");
  };
  const go = () => {
    const u = url.trim();
    if (!isUrl(u)) { tg.haptic("error"); return toast("Paste a valid http(s) link"); }
    tg.haptic("medium");
    onStream(u);
  };

  const movies = catalog?.movies, series = catalog?.series, upcoming = catalog?.upcoming;
  const loading = (wantMovies || wantSeries) && catalog === null && !failed;
  const nothing = !loading && !(movies?.items.length) && !(series?.items.length) && !(upcoming?.items.length);

  return (
    <div className="screen home">
      {catalog && catalog.featured.length > 0 && <Featured items={catalog.featured} base={base} onOpen={onOpenTitle} />}

      {config?.announcements.map((a) => (
        <div className="notice" key={a.id}><b>{a.title}</b><span className="sub" style={{ fontSize: 14 }}>{a.body}</span></div>
      ))}

      {history === null ? (
        <section className="section"><div className="section-head"><h2 className="h-section">Continue Watching</h2></div><SkeletonRail /></section>
      ) : cont.length > 0 && (
        <section className="section">
          <div className="section-head"><h2 className="h-section">Continue Watching</h2><button className="link-btn" onClick={() => goto("history")}>History</button></div>
          <div className="rail">{cont.map((v) => <VideoCard key={v.key} v={v} onOpen={onOpen} showProgress />)}</div>
        </section>
      )}

      {loading && (
        <>
          {wantMovies && <section className="section"><div className="section-head"><h2 className="h-section">Popular Movies</h2></div><PosterSkeletons /></section>}
          {wantSeries && <section className="section"><div className="section-head"><h2 className="h-section">Popular Series</h2></div><PosterSkeletons /></section>}
        </>
      )}
      {movies && movies.items.length > 0 && <Rail title="Popular Movies" kind="movie" items={movies.items} total={movies.total} base={base} onOpenTitle={onOpenTitle} onSeeAll={onSeeAll} />}
      {upcoming && upcoming.items.length > 0 && <Rail title="Upcoming Movies" kind="upcoming" items={upcoming.items} total={upcoming.total} base={base} onOpenTitle={onOpenTitle} onSeeAll={onSeeAll} />}
      {series && series.items.length > 0 && <Rail title="Popular Series" kind="tv" items={series.items} total={series.total} base={base} onOpenTitle={onOpenTitle} onSeeAll={onSeeAll} />}
      <section className="hero link-panel" id="open-media-link">
        <h1 className="h-hero">Paste a link. Press play.</h1>
        <form className="field" onSubmit={(e) => { e.preventDefault(); go(); }}>
          <Link2 size={18} strokeWidth={1.75} />
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" inputMode="url" autoCapitalize="off" autoCorrect="off" spellCheck={false} aria-label="Video URL" />
          <button type="button" className="chip-btn" onClick={paste}><ClipboardPaste size={16} strokeWidth={1.75} />Paste</button>
        </form>
        {config?.ads && credits <= 0 && (
          <button className="btn block" onClick={onUnlock} disabled={unlocking || (adStatus !== null && adStatus.left <= 0)}>
            <Lock size={17} strokeWidth={2} />{unlocking ? "Loading ad…" : adStatus !== null && adStatus.left <= 0 ? `Daily ad limit reached · next ad in ${fmtWait(adStatus.reset_at)}` : `Watch 1 ad to unlock ${config.ads.videos_per_ad} video${config.ads.videos_per_ad === 1 ? "" : "s"}`}
          </button>
        )}
        {config?.ads && credits <= 0 && adStatus !== null && adStatus.left > 0 && (
          <p className="sub" style={{ fontSize: 13, textAlign: "center", margin: 0 }}>{adStatus.left} of {adStatus.cap} ads left today</p>
        )}
        <button className={`btn block${config?.ads && credits <= 0 ? " ghost" : config?.ads ? " stack" : ""}`} onClick={go} disabled={busy || !url.trim()}>
          <span className="btn-row"><Play size={17} strokeWidth={2} fill="currentColor" />{busy ? "Preparing…" : "Start Streaming"}</span>
          {config?.ads && credits > 0 && (
            <span className="free">
              {credits <= 8 && <span className="dots" aria-hidden>{Array.from({ length: Math.min(Math.max(config.ads.videos_per_ad, credits), 8) }, (_, i) => <i key={i} className={i < credits ? "on" : ""} />)}</span>}
              You can watch {credits} more video{credits === 1 ? "" : "s"} free
            </span>
          )}
        </button>
      </section>

      {nothing && failed && (wantMovies || wantSeries) && <section className="section"><ErrorBox text={catalogError || catalog?.error || "Movies and series couldn't be loaded."} onRetry={onRetryCatalog} /></section>}
    </div>
  );
}
