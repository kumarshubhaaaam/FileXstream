import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "../lib/api";
import { prepareMegaItem } from "../lib/mega";
import type { Playback, PlaylistItem } from "../lib/types";

interface Props {
  pl: Playback;               // the Mega folder
  images: PlaylistItem[];     // images of the folder, in playlist order
  index: number;
  onIndex: (i: number) => void;
  onClose: () => void;
}

/** Full-screen image viewer for the images of a Mega folder. Same streaming path as videos: the file is fetched from
 *  Mega and decrypted in the browser; nothing passes through the server (except the iOS fallback relay). */
export default function ImageViewer({ pl, images, index, onIndex, onClose }: Props) {
  const it = images[index];
  const [src, setSrc] = useState("");
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  const [err, setErr] = useState("");
  const drag = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    let dead = false;
    setSrc(""); setState("loading"); setErr("");
    prepareMegaItem(pl, it)
      .then((p) => { if (!dead) setSrc(p.src); })
      .catch((e) => { if (!dead) { setState("error"); setErr(e instanceof ApiError ? e.message : "Couldn't open this image"); } });
    return () => { dead = true; };
  }, [pl, it]);

  const go = (d: number) => { const n = index + d; if (n >= 0 && n < images.length) onIndex(n); };
  const down = (e: React.PointerEvent) => { drag.current = { x: e.clientX, y: e.clientY }; };
  const up = (e: React.PointerEvent) => {
    const s = drag.current; drag.current = null;
    if (!s) return;
    const dx = e.clientX - s.x, dy = e.clientY - s.y;
    if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) go(dx < 0 ? 1 : -1); // swipe
  };

  return (
    <div className="iv" role="dialog" aria-label={it.name}>
      <div className="iv-top">
        <button className="p-btn" onClick={onClose} aria-label="Close"><ChevronDown size={26} strokeWidth={1.75} /></button>
        <div className="meta-block"><div className="t trunc">{it.name}</div><div className="meta trunc">{index + 1} / {images.length}{it.path ? ` · ${it.path}` : ""}</div></div>
      </div>
      <div className="iv-stage" onPointerDown={down} onPointerUp={up} onPointerCancel={() => { drag.current = null; }}>
        {src && state !== "error" && (
          <img src={src} alt={it.name} draggable={false} onLoad={() => setState("ok")} onError={() => { setState("error"); setErr("This image could not be loaded."); }}
            style={{ opacity: state === "ok" ? 1 : 0, transition: "opacity .2s" }} />
        )}
        {state === "loading" && <div className="spinner" aria-label="Loading" />}
        {state === "error" && (
          <div className="p-error"><div><b>Can't open this image</b><p>{err}</p><button className="btn ghost sm" onClick={onClose}>Close</button></div></div>
        )}
        {index > 0 && <button className="iv-nav l" onClick={() => go(-1)} aria-label="Previous image"><ChevronLeft size={24} strokeWidth={1.75} /></button>}
        {index < images.length - 1 && <button className="iv-nav r" onClick={() => go(1)} aria-label="Next image"><ChevronRight size={24} strokeWidth={1.75} /></button>}
      </div>
      <div className="iv-bottom meta">{it.size ? `${(it.size / 1048576).toFixed(it.size > 10485760 ? 0 : 1)} MB` : ""}</div>
    </div>
  );
}
