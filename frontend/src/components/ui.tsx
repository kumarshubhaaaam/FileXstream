import { Clapperboard, Play } from "lucide-react";
import type { ReactNode } from "react";
import { fmtTime, hostOf, PROVIDER_LABEL, timeAgo } from "../lib/format";

const subOf = (v: VideoItem) => (v.url.startsWith("fx://") ? (PROVIDER_LABEL[v.provider] ?? "Title") : hostOf(v.url));
import type { VideoItem } from "../lib/types";

export function Thumb({ v, showProgress }: { v: VideoItem; showProgress?: boolean }) {
  const pct = v.duration && v.position ? Math.min(100, (v.position / v.duration) * 100) : 0;
  return (
    <div className="thumb">
      {v.thumbnail ? <img src={v.thumbnail} alt="" loading="lazy" referrerPolicy="no-referrer" onError={(e) => (e.currentTarget.style.display = "none")} /> : <Play size={22} strokeWidth={1.6} />}
      {v.provider && <span className="prov">{PROVIDER_LABEL[v.provider] ?? v.provider}</span>}
      {v.duration > 0 && <span className="badge">{fmtTime(v.duration)}</span>}
      {showProgress && pct > 0 && <div className="progress"><span style={{ width: `${pct}%` }} /></div>}
    </div>
  );
}

export function VideoCard({ v, onOpen, showProgress }: { v: VideoItem; onOpen: (v: VideoItem) => void; showProgress?: boolean }) {
  return (
    <button className="card" onClick={() => onOpen(v)}>
      <Thumb v={v} showProgress={showProgress} />
      <div className="t clamp2">{v.title || hostOf(v.url)}</div>
      <div className="meta trunc">{subOf(v)}{v.updated_at ? ` · ${timeAgo(v.updated_at)}` : ""}</div>
    </button>
  );
}

export function VideoRow({ v, onOpen, action, showProgress }: { v: VideoItem; onOpen: (v: VideoItem) => void; action?: ReactNode; showProgress?: boolean }) {
  return (
    <div className="row">
      <button style={{ display: "contents" }} onClick={() => onOpen(v)} aria-label={`Play ${v.title}`}>
        <div style={{ width: 124, flex: "none" }}><Thumb v={v} showProgress={showProgress} /></div>
        <div className="body" style={{ textAlign: "left" }}>
          <div className="t clamp2">{v.title || hostOf(v.url)}</div>
          <div className="meta trunc" style={{ marginTop: 3 }}>{subOf(v)}</div>
          <div className="meta">{timeAgo(v.updated_at ?? v.saved_at)}</div>
        </div>
      </button>
      {action}
    </div>
  );
}

export function SkeletonRail() {
  return (
    <div className="rail">
      {[0, 1].map((i) => (
        <div key={i} className="card"><div className="skel" style={{ aspectRatio: "16/9", borderRadius: 12 }} /><div className="skel" style={{ height: 12, marginTop: 12, width: "80%" }} /><div className="skel" style={{ height: 10, marginTop: 8, width: "45%" }} /></div>
      ))}
    </div>
  );
}

export function SkeletonList({ n = 3 }: { n?: number }) {
  return (
    <div className="list">
      {Array.from({ length: n }, (_, i) => (
        <div className="row" key={i}><div className="skel" style={{ width: 124, aspectRatio: "16/9", borderRadius: 12 }} /><div style={{ flex: 1 }}><div className="skel" style={{ height: 12, width: "85%" }} /><div className="skel" style={{ height: 10, width: "40%", marginTop: 10 }} /></div></div>
      ))}
    </div>
  );
}

export function Empty({ icon, title, text }: { icon?: ReactNode; title: string; text: string }) {
  return (
    <div className="empty">
      {icon ?? <Clapperboard size={28} strokeWidth={1.5} />}
      <b>{title}</b>
      <p>{text}</p>
    </div>
  );
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="sheet" role="dialog" aria-label={title}>
        <div className="grab" />
        <div className="h-section" style={{ marginBottom: 6 }}>{title}</div>
        {children}
      </div>
    </>
  );
}
