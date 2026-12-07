import { ChevronLeft } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorBox, PosterCard, PosterSkeletons } from "../components/media";
import { api, ApiError } from "../lib/api";
import type { MediaCard, CatalogSection } from "../lib/types";
import "./discover.css";

/** "See all": the complete list of one section, loaded 24 at a time while the user scrolls. */
export default function Browse({ kind, base, onOpen, onClose }: { kind: CatalogSection; base: string; onOpen: (c: MediaCard) => void; onClose: () => void }) {
  const [items, setItems] = useState<MediaCard[]>([]);
  const [page, setPage] = useState(0);       // last page loaded
  const [pages, setPages] = useState(1);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const sentinel = useRef<HTMLDivElement>(null);
  const busy = useRef(false);

  const load = useCallback(async (p: number) => {
    if (busy.current) return;
    busy.current = true; setLoading(true); setErr("");
    try {
      const r = await api.discoverList(kind, p);
      setItems((cur) => { const seen = new Set(cur.map((x) => x.id)); return [...cur, ...r.items.filter((x) => !seen.has(x.id))]; });
      setPage(r.page); setPages(r.pages);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Couldn't load this list.");
    } finally { busy.current = false; setLoading(false); }
  }, [kind]);

  useEffect(() => { void load(1); }, [load]);

  const more = page < pages && !err;
  useEffect(() => {
    const el = sentinel.current;
    if (!el || !more) return;
    if (typeof IntersectionObserver === "undefined") { void load(page + 1); return; }
    const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) void load(page + 1); }, { rootMargin: "400px" });
    io.observe(el);
    return () => io.disconnect();
  }, [more, page, load, items.length]);

  const name = kind === "upcoming" ? "Upcoming Movies" : kind === "movie" ? "Popular Movies" : "Popular Series";
  return (
    <div className="layer browse" role="dialog" aria-label={name}>
      <div className="layer-in">
        <div className="layer-head">
          <button className="icon-btn" onClick={onClose} aria-label="Back"><ChevronLeft size={24} strokeWidth={1.75} /></button>
          <h1 className="h-title">{name}</h1>
        </div>
        {items.length > 0 && <div className="pgrid">{items.map((c) => <PosterCard key={c.id} c={c} base={base} onOpen={onOpen} />)}</div>}
        {items.length === 0 && loading && <PosterSkeletons n={12} grid />}
        {err && <ErrorBox text={err} onRetry={() => load(page + 1)} />}
        {more && <div className="more" ref={sentinel}>{loading && <span className="spin" aria-label="Loading" />}</div>}
      </div>
    </div>
  );
}
