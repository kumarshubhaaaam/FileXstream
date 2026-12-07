import { Clapperboard, Star } from "lucide-react";
import { useState, type ReactNode } from "react";
import { img, kindLabel, fmtDate } from "../lib/format";
import type { MediaCard } from "../lib/types";

/** Lazy image with a quiet fade-in. The surface behind it is the skeleton, so layout never jumps. */
export function LazyImg({ src, srcSet, sizes, alt = "", className, onFail }: { src: string; srcSet?: string; sizes?: string; alt?: string; className?: string; onFail?: () => void }) {
  const [state, setState] = useState<"load" | "ok" | "bad">("load");
  if (!src || state === "bad") return null;
  return (
    <img className={`lz${state === "ok" ? " in" : ""}${className ? ` ${className}` : ""}`} src={src} srcSet={srcSet} sizes={sizes} alt={alt}
      loading="lazy" decoding="async" referrerPolicy="no-referrer" draggable={false}
      onLoad={() => setState("ok")} onError={() => { setState("bad"); onFail?.(); }} />
  );
}

export function Rating({ value, src }: { value: number | null; src: string }) {
  if (value === null || value === undefined || !src) return null;
  return <span className="rate" title={src === "imdb" ? "IMDb rating" : "TMDB score"}><Star size={11} strokeWidth={0} fill="currentColor" />{src === "imdb" ? "IMDb " : "TMDB "}{value.toFixed(1)}</span>;
}

/** Poster with the kind indicator and the rating on it. */
export function Poster({ c, base }: { c: Pick<MediaCard, "poster" | "title" | "kind" | "rating" | "rating_src" | "upcoming" | "release_pending">; base: string }) {
  return (
    <div className="poster">
      <Clapperboard size={22} strokeWidth={1.5} className="ph" />
      <LazyImg src={img(base, c.poster, "w342")} srcSet={`${img(base, c.poster, "w185")} 185w, ${img(base, c.poster, "w342")} 342w, ${img(base, c.poster, "w500")} 500w`} sizes="(max-width: 480px) 33vw, 160px" alt="" />
      <span className="kind">{c.release_pending ? "Date pending" : c.upcoming ? "Upcoming" : kindLabel(c.kind)}</span>
      <Rating value={c.rating} src={c.rating_src} />
    </div>
  );
}

export function PosterCard({ c, base, onOpen }: { c: MediaCard; base: string; onOpen: (c: MediaCard) => void }) {
  return (
    <button className="pcard" onClick={() => onOpen(c)} aria-label={`${c.title}${c.year ? `, ${c.year}` : ""}, ${kindLabel(c.kind)}`}>
      <Poster c={c} base={base} />
      <div className="t clamp2">{c.title}</div>
      <div className="meta">{c.release_pending ? "Release date pending" : c.upcoming ? (fmtDate(c.date ?? "") || "Coming soon") : (c.year || "")}</div>
    </button>
  );
}

export function PosterSkeletons({ n = 6, grid }: { n?: number; grid?: boolean }) {
  return (
    <div className={grid ? "pgrid" : "rail"} aria-hidden>
      {Array.from({ length: n }, (_, i) => (
        <div className="pcard" key={i}><div className="poster skel" /><div className="skel" style={{ height: 11, marginTop: 10, width: "85%" }} /><div className="skel" style={{ height: 9, marginTop: 7, width: "35%" }} /></div>
      ))}
    </div>
  );
}

export function ErrorBox({ text, onRetry, action = "Try again" }: { text: string; onRetry?: () => void; action?: ReactNode }) {
  return (
    <div className="empty" role="alert">
      <b>Couldn't load this</b>
      <p>{text}</p>
      {onRetry && <button className="chip-btn" style={{ marginTop: 14 }} onClick={onRetry}>{action}</button>}
    </div>
  );
}

/** Friendly "not available" message, used inline (title page) and in a sheet (when playback fails). */
export function Sorry({ name, compact }: { name?: string; compact?: boolean }) {
  return (
    <div className={`sorry${compact ? " compact" : ""}`} role="status">
      <div className="sorry-ic"><Clapperboard size={compact ? 18 : 22} strokeWidth={1.5} /></div>
      <div>
        <div className="sorry-t">Sorry, this isn't available right now</div>
        <p className="sorry-s">{name ? <b>{name}</b> : "This title"} can't be played at the moment. We're working hard to bring it to you, please check back soon.</p>
      </div>
    </div>
  );
}
