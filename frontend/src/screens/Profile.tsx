import { Trash2 } from "lucide-react";
import { tg } from "../lib/tg";
import type { Me, Prefs } from "../lib/types";
import { Avatar } from "./Home";

const QUALITIES = ["auto", "1080p", "720p", "480p", "360p"];
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

export default function Profile({ me, prefs, onChange, onClearHistory }: {
  me: Me | null; prefs: Prefs; onChange: (p: Prefs) => void; onClearHistory: () => void;
}) {
  const set = (patch: Partial<Prefs>) => { tg.haptic("select"); onChange({ ...prefs, ...patch }); };
  const name = [me?.first_name, me?.last_name].filter(Boolean).join(" ") || "Guest";
  return (
    <div className="screen">
      <div className="topbar" style={{ marginBottom: 22 }}><h1 className="h-title">Profile</h1></div>

      <div style={{ display: "flex", alignItems: "center", gap: 16, marginBottom: 32 }}>
        <Avatar me={me} large />
        <div style={{ minWidth: 0 }}>
          <div className="h-section" style={{ fontSize: 18 }}>{name}</div>
          <div className="meta">{me?.username ? `@${me.username}` : `ID ${me?.id ?? ""}`}</div>
        </div>
      </div>

      <div className="label" style={{ margin: "0 4px 10px" }}>Playback</div>
      <div className="group">
        <div className="cell"><span className="k">Default quality</span>
          <select className="sel" value={prefs.quality} onChange={(e) => set({ quality: e.target.value })}>{QUALITIES.map((q) => <option key={q} value={q}>{q === "auto" ? "Auto" : q}</option>)}</select></div>
        <div className="cell"><span className="k">Default speed</span>
          <select className="sel" value={prefs.speed} onChange={(e) => set({ speed: Number(e.target.value) })}>{SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}</select></div>
        <div className="cell"><span className="k">Autoplay</span>
          <button className="switch" role="switch" aria-checked={prefs.autoplay} aria-label="Autoplay" onClick={() => set({ autoplay: !prefs.autoplay })} /></div>
      </div>

      <div className="label" style={{ margin: "28px 4px 10px" }}>Appearance</div>
      <div className="group">
        <div className="cell"><span className="k">Theme</span>
          <div className="seg">{(["auto", "light", "dark"] as const).map((t) => (
            <button key={t} aria-pressed={prefs.theme === t} onClick={() => set({ theme: t })}>{t[0].toUpperCase() + t.slice(1)}</button>))}</div></div>
      </div>

      <div className="label" style={{ margin: "28px 4px 10px" }}>Data</div>
      <div className="group">
        <div className="cell"><div><div className="k">Clear watch history</div><div className="hint">Removes progress for every video</div></div>
          <button className="chip-btn" onClick={onClearHistory}><Trash2 size={15} strokeWidth={1.75} />Clear</button></div>
      </div>
      <p className="meta" style={{ margin: "24px 4px 0", textAlign: "center" }}>File XStream · Plays links you provide, directly from their source.</p>
      <p className="meta" style={{ margin: "8px 4px 0", textAlign: "center", fontSize: 11.5 }}>Movie and series information from TMDB. This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
    </div>
  );
}
