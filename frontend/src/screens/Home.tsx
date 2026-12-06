import { ClipboardPaste, Link2, Lock, Play } from "lucide-react";
import { useState } from "react";
import Logo from "../components/Logo";
import { SkeletonRail, VideoCard, Empty } from "../components/ui";
import { fmtWait, isUrl } from "../lib/format";
import { tg } from "../lib/tg";
import type { AdStatus, AppConfig, Me, VideoItem } from "../lib/types";

interface Props {
  me: Me | null;
  config: AppConfig | null;
  credits: number;
  unlocking: boolean;
  adStatus: AdStatus | null;
  onUnlock: () => void;
  history: VideoItem[] | null;
  saved: VideoItem[] | null;
  initialUrl: string;
  busy: boolean;
  onStream: (url: string) => void;
  onOpen: (v: VideoItem) => void;
  goto: (tab: "history" | "saved" | "profile") => void;
  toast: (m: string) => void;
}

export function Avatar({ me, large }: { me: Me | null; large?: boolean }) {
  const initial = (me?.first_name || "?").slice(0, 1).toUpperCase();
  return <div className={`avatar${large ? " lg" : ""}`}>{me?.photo_url ? <img src={me.photo_url} alt="" referrerPolicy="no-referrer" /> : initial}</div>;
}

export default function Home({ me, config, credits, unlocking, adStatus, onUnlock, history, saved, initialUrl, busy, onStream, onOpen, goto, toast }: Props) {
  const [url, setUrl] = useState(initialUrl);
  const cont = (history ?? []).filter((h) => !h.finished && (h.position ?? 0) > 5);
  const recent = (history ?? []).slice(0, 6);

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

  return (
    <div className="screen">
      <div className="topbar">
        <div className="wordmark"><Logo size={40} />File XStream</div>
        <button onClick={() => goto("profile")} aria-label="Profile"><Avatar me={me} /></button>
      </div>

      {config?.announcements.map((a) => (
        <div className="notice" key={a.id}><b>{a.title}</b><span className="sub" style={{ fontSize: 14 }}>{a.body}</span></div>
      ))}

      <section className="hero">
        <h1 className="h-hero">Paste a link.<br />Press play.</h1>
        <p className="sub">Stream MP4, HLS, DASH and more without leaving Telegram.</p>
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

      <section className="section">
        <div className="section-head"><h2 className="h-section">Continue Watching</h2></div>
        {history === null ? <SkeletonRail /> : cont.length ? (
          <div className="rail">{cont.slice(0, 8).map((v) => <VideoCard key={v.key} v={v} onOpen={onOpen} showProgress />)}</div>
        ) : <Empty title="Nothing in progress" text="Videos you pause midway will wait for you here." />}
      </section>

      <section className="section">
        <div className="section-head"><h2 className="h-section">Recently Watched</h2>{recent.length > 0 && <button className="link-btn" onClick={() => goto("history")}>See all</button>}</div>
        {history === null ? <SkeletonRail /> : recent.length ? (
          <div className="rail">{recent.map((v) => <VideoCard key={v.key} v={v} onOpen={onOpen} />)}</div>
        ) : <Empty title="No history yet" text="Everything you watch is kept here, privately." />}
      </section>

      <section className="section">
        <div className="section-head"><h2 className="h-section">Saved</h2>{(saved?.length ?? 0) > 0 && <button className="link-btn" onClick={() => goto("saved")}>See all</button>}</div>
        {saved === null ? <SkeletonRail /> : saved.length ? (
          <div className="rail">{saved.slice(0, 8).map((v) => <VideoCard key={v.key} v={v} onOpen={onOpen} />)}</div>
        ) : <Empty title="Nothing saved" text="Save a video from the player to keep it close." />}
      </section>

      <section className="section">
        <div className="section-head"><h2 className="h-section">Supported Platforms</h2></div>
        <div className="platforms">
          {(config?.providers ?? []).map((p) => (
            <span key={p.id} className={`platform${p.enabled ? "" : " off"}`}><span className="dot" />{p.name}</span>
          ))}
        </div>
      </section>
    </div>
  );
}
