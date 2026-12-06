import { Bookmark, History as HistoryIcon, Trash2, X } from "lucide-react";
import { Empty, SkeletonList, VideoRow } from "../components/ui";
import type { VideoItem } from "../lib/types";

export function HistoryScreen({ items, onOpen, onRemove, onClear }: {
  items: VideoItem[] | null; onOpen: (v: VideoItem) => void; onRemove: (v: VideoItem) => void; onClear: () => void;
}) {
  return (
    <div className="screen">
      <div className="topbar" style={{ marginBottom: 22 }}>
        <h1 className="h-title">History</h1>
        {!!items?.length && <button className="chip-btn" onClick={onClear}><Trash2 size={15} strokeWidth={1.75} />Clear</button>}
      </div>
      {items === null ? <SkeletonList /> : items.length ? (
        <div className="list">
          {items.map((v) => (
            <VideoRow key={v.key} v={v} onOpen={onOpen} showProgress
              action={<button className="icon-btn" aria-label="Remove from history" onClick={() => onRemove(v)}><X size={18} strokeWidth={1.75} /></button>} />
          ))}
        </div>
      ) : <Empty icon={<HistoryIcon size={28} strokeWidth={1.5} />} title="Your history is empty" text="Videos you watch will appear here, with your progress." />}
    </div>
  );
}

export function SavedScreen({ items, onOpen, onRemove }: {
  items: VideoItem[] | null; onOpen: (v: VideoItem) => void; onRemove: (v: VideoItem) => void;
}) {
  return (
    <div className="screen">
      <div className="topbar" style={{ marginBottom: 22 }}><h1 className="h-title">Saved</h1></div>
      {items === null ? <SkeletonList /> : items.length ? (
        <div className="list">
          {items.map((v) => (
            <VideoRow key={v.key} v={v} onOpen={onOpen}
              action={<button className="icon-btn" aria-label="Remove from saved" onClick={() => onRemove(v)}><Bookmark size={18} strokeWidth={1.75} fill="currentColor" /></button>} />
          ))}
        </div>
      ) : <Empty icon={<Bookmark size={28} strokeWidth={1.5} />} title="Nothing saved yet" text="Tap the bookmark in the player to keep a video here." />}
    </div>
  );
}
