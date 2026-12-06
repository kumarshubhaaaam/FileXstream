import { ChevronLeft, Film, Image as ImageIcon, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Empty } from "../components/ui";
import { fmtTime } from "../lib/format";
import { megaThumb } from "../lib/mega";
import type { Playback, PlaylistItem } from "../lib/types";
import "./playlist.css";

interface Props {
  pl: Playback;                      // kind === "playlist" (a Mega folder)
  nowKey?: string;                   // file that is playing right now
  busyId: string | null;             // file being opened
  onPlay: (it: PlaylistItem) => void;
  onPlayAll: () => void;
  onClose: () => void;
}

type Filter = "all" | "video" | "image";

const fmtSize = (n: number) => {
  if (!n) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${u[i]}`;
};

function ItemThumb({ folder, it }: { folder: string; it: PlaylistItem }) {
  const ref = useRef<HTMLDivElement>(null);
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!it.th || !el) return;
    let dead = false;
    const load = () => { megaThumb(folder, it).then((u) => { if (!dead && u) setSrc(u); }); };
    if (typeof IntersectionObserver === "undefined") { load(); return () => { dead = true; }; }
    // only rows that are (nearly) on screen ask Mega for their thumbnail
    const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { io.disconnect(); load(); } }, { rootMargin: "320px" });
    io.observe(el);
    return () => { dead = true; io.disconnect(); };
  }, [folder, it.id, it.th]); // eslint-disable-line react-hooks/exhaustive-deps

  const dur = it.duration ?? 0;
  const pct = dur && it.position ? Math.min(100, (it.position / dur) * 100) : 0;
  const Icon = it.type === "image" ? ImageIcon : Film;
  return (
    <div className={`thumb${src ? " pl-fade" : ""}`} ref={ref}>
      {src ? <img src={src} alt="" /> : <Icon size={22} strokeWidth={1.6} />}
      <span className="prov">{it.type === "image" ? "Image" : "Video"}</span>
      {(dur > 0 || it.size > 0) && <span className="badge">{dur > 0 ? fmtTime(dur) : fmtSize(it.size)}</span>}
      {it.type === "video" && pct > 0 && <div className="progress"><span style={{ width: `${pct}%` }} /></div>}
    </div>
  );
}

export default function Playlist({ pl, nowKey, busyId, onPlay, onPlayAll, onClose }: Props) {
  const items = pl.items ?? [];
  const folder = pl.folder_id ?? "";
  const videos = pl.videos ?? items.filter((i) => i.type === "video").length;
  const images = pl.images ?? items.filter((i) => i.type === "image").length;
  const [filter, setFilter] = useState<Filter>("all");
  const shown = useMemo(() => (filter === "all" ? items : items.filter((i) => i.type === filter)), [items, filter]);
  const grouped = shown.some((i) => i.path);

  const rows: JSX.Element[] = [];
  let last: string | null = null;
  for (const it of shown) {
    if (grouped && it.path !== last) {
      rows.push(<div className="pl-group" key={`g:${it.path}`}>{it.path || "Main folder"}</div>);
      last = it.path;
    }
    const now = nowKey === it.key;
    rows.push(
      <button key={it.id} className={`pl-row${now ? " now" : ""}`} disabled={busyId !== null} onClick={() => onPlay(it)} aria-label={`${it.type === "image" ? "Open" : "Play"} ${it.name}`}>
        <ItemThumb folder={folder} it={it} />
        <div className="body">
          <div className="t clamp2">{it.name}</div>
          <div className="meta trunc">{busyId === it.id ? "Opening…" : [fmtSize(it.size), it.finished ? "Watched" : ""].filter(Boolean).join(" · ")}</div>
          {now && <div className="pl-tag"><span className="pl-eq" aria-hidden><i /><i /><i /></span>Now playing</div>}
        </div>
      </button>,
    );
  }

  return (
    <div className="pl" role="dialog" aria-label={pl.title}>
      <div className="pl-in">
        <div className="pl-head">
          <button className="icon-btn" onClick={onClose} aria-label="Back"><ChevronLeft size={24} strokeWidth={1.75} /></button>
          <h1 className="h-title clamp2">{pl.title || "Mega folder"}</h1>
        </div>
        <p className="meta pl-sum">
          {[videos ? `${videos} video${videos === 1 ? "" : "s"}` : "", images ? `${images} image${images === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · ")}
        </p>

        <div className="pl-actions">
          {videos > 0 && (
            <button className="btn" onClick={onPlayAll} disabled={busyId !== null}>
              <Play size={17} strokeWidth={2} fill="currentColor" />Play all
            </button>
          )}
          {videos > 0 && images > 0 && (
            <div className="seg" role="group" aria-label="Filter">
              {([["all", "All"], ["video", "Videos"], ["image", "Images"]] as [Filter, string][]).map(([k, l]) => (
                <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>{l}</button>
              ))}
            </div>
          )}
        </div>

        {pl.truncated && <div className="pl-note">Showing the first {items.length} of {pl.total} files in this folder.</div>}
        {shown.length ? <div>{rows}</div> : <Empty title="Nothing here" text="This folder has no files of this kind." />}
      </div>
    </div>
  );
}
