/* eslint-disable @typescript-eslint/no-explicit-any */
import {
  Bookmark, Captions, ChevronDown, Flag, Gauge, Maximize, Minimize, Pause, PictureInPicture2, Play, RotateCcw,
  RotateCw, Ratio, Settings2, SkipBack, SkipForward, Volume2, VolumeX,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Sheet } from "../components/ui";
import { fmtTime, hostOf, PROVIDER_LABEL } from "../lib/format";
import { tg } from "../lib/tg";
import { playerOrigin, readEmbedEvent, sendEmbedCommand } from "../lib/embedBridge";
import type { Playback, Prefs } from "../lib/types";

interface Props {
  pb: Playback;
  prefs: Prefs;
  saved: boolean;
  onToggleSave: () => void;
  onClose: () => void;
  onProgress: (position: number, duration: number) => void;
  onFail: (message: string) => void;
  onReport: (reason: string) => void;
  // Mega folder playlist (all optional): previous/next file, "3 / 12" label, and what to do when the video ends
  onPrev?: () => void;
  onNext?: () => void;
  onEnded?: () => void;
  queueLabel?: string;
  episodeNav?: boolean; // series episode: show Previous / Next episode buttons (embedded players have no controls of ours)
}

interface Level { index: number; label: string }
interface Track { id: number; label: string }
type SheetKind = "quality" | "speed" | "subs" | "report" | "view" | null;
type Fit = "contain" | "cover" | "fill";
const clamp = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x));

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
const REASONS: [string, string][] = [["illegal", "Illegal content"], ["adult", "Adult / not age-appropriate"], ["copyright", "Copyright"], ["harmful", "Harmful or abusive"], ["other", "Something else"]];

export default function Player({ pb, prefs, saved, onToggleSave, onClose, onProgress, onFail, onReport, onPrev, onNext, onEnded, queueLabel, episodeNav }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const vid = useRef<HTMLVideoElement>(null);
  const iframe = useRef<HTMLIFrameElement>(null);
  const [bridgeReady, setBridgeReady] = useState(false);
  const [frameLoaded, setFrameLoaded] = useState(false);
  const embedProgress = useRef<{ position: number; duration: number } | null>(null);
  const hlsRef = useRef<any>(null);
  const dashRef = useRef<any>(null);
  const hideTimer = useRef<number>(0);
  const tapRef = useRef({ t: 0, side: 0, timer: 0 });
  const retries = useRef(0);
  const lastTime = useRef(pb.resume_at || 0);
  const endedRef = useRef(onEnded);
  endedRef.current = onEnded;
  const [attempt, setAttempt] = useState(0);

  const [playing, setPlaying] = useState(false);
  const [cur, setCur] = useState(0);
  const [dur, setDur] = useState(pb.duration || 0);
  const [buffered, setBuffered] = useState(0);
  const [buffering, setBuffering] = useState(pb.kind !== "embed");
  const [show, setShow] = useState(true);
  const [error, setError] = useState<string | null>(pb.mixed_content ? "This source uses an insecure (http) connection, which Telegram blocks. Ask the host for an https link." : null);
  const [speed, setSpeed] = useState(prefs.speed);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [levels, setLevels] = useState<Level[]>([]);
  const [level, setLevel] = useState(-1);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [track, setTrack] = useState(-1);
  const [fs, setFs] = useState(false);
  const [pip, setPip] = useState(false);
  const [sheet, setSheet] = useState<SheetKind>(null);
  const [fx, setFx] = useState<{ side: "l" | "r"; n: number } | null>(null);
  const [drag, setDrag] = useState<number | null>(null);
  const [fit, setFit] = useState<Fit>("contain");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [ar, setAr] = useState(16 / 9);
  const [res, setRes] = useState("");
  const stageRef = useRef<HTMLDivElement>(null);
  const ptrs = useRef(new Map<number, { x: number; y: number }>());
  const gest = useRef({ d: 0, z: 1, moved: false, px: 0, py: 0 });

  const isEmbed = pb.kind === "embed";
  const canPip = typeof document !== "undefined" && (document as any).pictureInPictureEnabled && !isEmbed;

  const bridgeOrigin = pb.provider === "external_embed" ? playerOrigin(pb.src) : null;
  const command = (c: Parameters<typeof sendEmbedCommand>[2]) => sendEmbedCommand(iframe.current?.contentWindow, bridgeOrigin, c);
  // Only the exact cooperative frame may report progress. Ignore all other messages.
  useEffect(() => {
    if (!isEmbed || !bridgeOrigin) return;
    let ready = false;
    let lastSaved = 0;
    let lastPosition = -1;
    const flush = () => {
      const p = embedProgress.current;
      if (p && p.position !== lastPosition) { onProgress(p.position, p.duration); lastPosition = p.position; lastSaved = Date.now(); }
    };
    const listener = (event: MessageEvent) => {
      const data = readEmbedEvent(event, bridgeOrigin, iframe.current?.contentWindow ?? null);
      if (!data) return;
      if (data.type === "ready") {
        if (ready) return;
        ready = true; setBridgeReady(true);
        if (lastTime.current > 5) sendEmbedCommand(iframe.current?.contentWindow, bridgeOrigin, { action: "seek", time: lastTime.current });
        return;
      }
      if (!ready) return;
      embedProgress.current = data;
      lastTime.current = data.position; setCur(data.position); setDur(data.duration);
      if (data.type === "ended" || Date.now() - lastSaved >= 10000) flush();
    };
    const vis = () => { if (document.visibilityState === "hidden") flush(); };
    window.addEventListener("message", listener); window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", vis);
    return () => { window.removeEventListener("message", listener); window.removeEventListener("pagehide", flush); document.removeEventListener("visibilitychange", vis); flush(); };
  }, [isEmbed, bridgeOrigin, attempt, onProgress]);

  // -------- controls visibility
  const poke = useCallback(() => {
    setShow(true);
    window.clearTimeout(hideTimer.current);
    hideTimer.current = window.setTimeout(() => setShow(false), 3200);
  }, []);
  useEffect(() => { if (!playing || sheet || drag !== null) { window.clearTimeout(hideTimer.current); setShow(true); } else poke(); }, [playing, sheet, drag, poke]);
  useEffect(() => () => window.clearTimeout(hideTimer.current), []);

  // -------- engine
  useEffect(() => {
    const v = vid.current;
    if (!v || isEmbed || pb.mixed_content) return;
    let dead = false;
    setError(null);
    setBuffering(true);
    setLevels([]); setTracks([]); setLevel(-1); setTrack(-1);
    const startAt = lastTime.current;

    const fail = (msg: string) => { if (!dead) { setError(msg); setBuffering(false); onFail(msg); } };
    const applyDefaultQuality = (list: Level[], set: (i: number) => void) => {
      if (prefs.quality === "auto") return;
      const want = parseInt(prefs.quality, 10);
      const nums = list.map((l) => ({ l, h: parseInt(l.label, 10) })).filter((x) => !isNaN(x.h));
      if (!nums.length) return;
      const best = nums.filter((x) => x.h <= want).sort((a, b) => b.h - a.h)[0] ?? nums.sort((a, b) => a.h - b.h)[0];
      set(best.l.index); setLevel(best.l.index);
    };

    try {
      const origin = new URL(pb.src).origin;
      if (!document.head.querySelector(`link[rel="preconnect"][href="${origin}"]`)) {
        const l = document.createElement("link"); l.rel = "preconnect"; l.href = origin; l.crossOrigin = "anonymous";
        document.head.appendChild(l);
      }
    } catch { /* noop */ }

    (async () => {
      try {
        if (pb.kind === "native") {
          v.src = pb.src;
        } else if (pb.kind === "hls") {
          const Hls = (await import("hls.js")).default;
          if (dead) return;
          if (Hls.isSupported()) {
            const hls = new Hls({
              startPosition: startAt || -1, enableWorker: true, lowLatencyMode: false,
              // start from a measured bitrate, not the first (often highest) rendition listed in the manifest
              startLevel: -1, testBandwidth: true, startFragPrefetch: true,
              // never fetch more pixels than the player shows (phone portrait = 360p/480p is plenty)
              capLevelToPlayerSize: true,
              maxBufferLength: 60, maxMaxBufferLength: 120, maxBufferSize: 80 * 1000 * 1000, backBufferLength: 30,
              abrBandWidthFactor: 0.9, abrBandWidthUpFactor: 0.65, maxStarvationDelay: 3,
              fragLoadPolicy: { default: { maxTimeToFirstByteMs: 12000, maxLoadTimeMs: 60000, timeoutRetry: { maxNumRetry: 4, retryDelayMs: 300, maxRetryDelayMs: 3000 }, errorRetry: { maxNumRetry: 5, retryDelayMs: 500, maxRetryDelayMs: 4000 } } },
            });
            hlsRef.current = hls;
            hls.on(Hls.Events.MANIFEST_PARSED, (_: any, d: any) => {
              const list: Level[] = d.levels.map((l: any, i: number) => ({ index: i, label: l.height ? `${l.height}p` : `${Math.round(l.bitrate / 1000)}k` }))
                .sort((a: Level, b: Level) => parseInt(b.label) - parseInt(a.label));
              setLevels(list);
              applyDefaultQuality(list, (i) => { hls.currentLevel = i; });
            });
            hls.on(Hls.Events.SUBTITLE_TRACKS_UPDATED, (_: any, d: any) =>
              setTracks(d.subtitleTracks.map((t: any, i: number) => ({ id: i, label: t.name || t.lang || `Track ${i + 1}` }))));
            hls.on(Hls.Events.ERROR, (_: any, data: any) => {
              if (!data.fatal) return;
              if (data.type === Hls.ErrorTypes.NETWORK_ERROR && retries.current < 3) { retries.current++; hls.startLoad(); }
              else if (data.type === Hls.ErrorTypes.MEDIA_ERROR && retries.current < 3) { retries.current++; hls.recoverMediaError(); }
              else if (data.type === Hls.ErrorTypes.NETWORK_ERROR) fail("The stream could not be loaded. The host may block playback from other sites, or the link has expired.");
              else fail("This stream could not be played on your device.");
            });
            hls.loadSource(pb.src);
            hls.attachMedia(v);
          } else if (v.canPlayType("application/vnd.apple.mpegurl")) {
            v.src = pb.src;
          } else fail("HLS playback isn't supported on this device.");
        } else if (pb.kind === "dash") {
          const mod: any = await import("dashjs");
          if (dead) return;
          const dashjs = mod.default ?? mod;
          const p = dashjs.MediaPlayer().create();
          dashRef.current = p;
          p.updateSettings({ streaming: { buffer: { fastSwitchEnabled: true } } });
          p.on("streamInitialized", () => {
            const list: Level[] = (p.getBitrateInfoListFor("video") || []).map((b: any) => ({ index: b.qualityIndex, label: b.height ? `${b.height}p` : `${Math.round(b.bitrate / 1000)}k` }))
              .sort((a: Level, b: Level) => parseInt(b.label) - parseInt(a.label));
            setLevels(list);
            applyDefaultQuality(list, (i) => { p.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false } } } }); p.setQualityFor("video", i); });
            const txt = p.getTracksFor("text") || [];
            setTracks(txt.map((t: any, i: number) => ({ id: i, label: t.labels?.[0]?.text || t.lang || `Track ${i + 1}` })));
          });
          p.on("error", (e: any) => {
            if (retries.current < 2) { retries.current++; p.attachSource(pb.src); }
            else fail(e?.error?.code === 25 || e?.error?.code === 27 ? "The stream is protected or blocked from playing here." : "This stream could not be played.");
          });
          p.initialize(v, pb.src, prefs.autoplay);
          if (startAt) p.seek(startAt);
        }
        if (pb.kind !== "dash") {
          const seekStart = () => { if (startAt && isFinite(v.duration)) v.currentTime = startAt; };
          v.addEventListener("loadedmetadata", seekStart, { once: true });
        }
        v.playbackRate = speed;
        if (prefs.autoplay && pb.kind !== "dash") v.play().catch(() => setPlaying(false));
      } catch {
        fail("The player could not be started.");
      }
    })();

    return () => {
      dead = true;
      try { hlsRef.current?.destroy(); } catch { /* noop */ }
      try { dashRef.current?.reset(); } catch { /* noop */ }
      hlsRef.current = null; dashRef.current = null;
      v.removeAttribute("src"); v.load();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pb.src, attempt]);

  // -------- element events
  useEffect(() => {
    const v = vid.current;
    if (!v || isEmbed) return;
    const on = (ev: string, fn: () => void) => { v.addEventListener(ev, fn); return () => v.removeEventListener(ev, fn); };
    const offs = [
      on("play", () => setPlaying(true)),
      on("pause", () => { setPlaying(false); onProgress(v.currentTime, v.duration || 0); }),
      on("waiting", () => setBuffering(true)),
      on("playing", () => { setBuffering(false); retries.current = 0; }),
      on("canplay", () => setBuffering(false)),
      on("seeking", () => setBuffering(true)),
      on("seeked", () => setBuffering(false)),
      on("loadedmetadata", () => { if (v.videoWidth && v.videoHeight) { setAr(v.videoWidth / v.videoHeight); setRes(`${v.videoWidth}×${v.videoHeight}`); } }),
      on("resize", () => { if (v.videoWidth && v.videoHeight) { setAr(v.videoWidth / v.videoHeight); setRes(`${v.videoWidth}×${v.videoHeight}`); } }),
      on("durationchange", () => isFinite(v.duration) && setDur(v.duration)),
      on("volumechange", () => { setVolume(v.volume); setMuted(v.muted); }),
      on("ratechange", () => setSpeed(v.playbackRate)),
      on("timeupdate", () => {
        lastTime.current = v.currentTime;
        setCur(v.currentTime);
        const b = v.buffered;
        for (let i = 0; i < b.length; i++) if (b.start(i) <= v.currentTime && b.end(i) >= v.currentTime) setBuffered(b.end(i));
      }),
      on("enterpictureinpicture", () => setPip(true)),
      on("leavepictureinpicture", () => setPip(false)),
      on("ended", () => { setPlaying(false); onProgress(v.duration, v.duration); endedRef.current?.(); }),
      on("addtrack", () => syncNativeTracks()),
      on("error", () => {
        if (pb.kind === "dash" || hlsRef.current) return; // handled by the engine
        if (retries.current < 1) { retries.current++; setAttempt((a) => a + 1); return; }
        const msg = pb.provider === "mkv" && (v.error?.code === 3 || v.error?.code === 4)
          ? "This device cannot decode this MKV video. Ask the owner for an MP4 (H.264/AAC) or HLS version."
          : v.error?.code === 4 ? "This format isn't supported, or the host blocks playback from here." : "Playback failed. Check your connection and try again.";
        setError(msg); setBuffering(false); onFail(msg);
      }),
    ];
    const syncNativeTracks = () => {
      if (hlsRef.current || dashRef.current) return;
      const list: Track[] = [];
      for (let i = 0; i < v.textTracks.length; i++) { const t = v.textTracks[i]; if (t.kind === "subtitles" || t.kind === "captions") list.push({ id: i, label: t.label || t.language || `Track ${i + 1}` }); }
      setTracks(list);
    };
    return () => offs.forEach((f) => f());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isEmbed, pb.src]);

  // -------- stall guard: long rebuffer on Auto -> cap quality one step lower (hls.js only)
  useEffect(() => {
    if (!buffering || error || isEmbed) return;
    const t = window.setTimeout(() => {
      const h = hlsRef.current;
      if (!h || !h.autoLevelEnabled || h.currentLevel <= 0) return;
      h.autoLevelCapping = h.currentLevel - 1;
    }, 4000);
    return () => window.clearTimeout(t);
  }, [buffering, error, isEmbed]);

  // -------- progress persistence
  useEffect(() => {
    const flush = () => { const v = vid.current; if (v && !isEmbed && isFinite(v.duration) && v.currentTime > 1) onProgress(v.currentTime, v.duration); };
    const iv = window.setInterval(() => { if (vid.current && !vid.current.paused) flush(); }, 10000);
    const vis = () => { if (document.visibilityState === "hidden") flush(); };
    document.addEventListener("visibilitychange", vis);
    window.addEventListener("pagehide", flush);
    return () => { window.clearInterval(iv); document.removeEventListener("visibilitychange", vis); window.removeEventListener("pagehide", flush); flush(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isEmbed]);

  // -------- fullscreen state: browser and Telegram can change independently
  useEffect(() => {
    const onFs = () => {
      const on = tg.isFullscreen;
      setFs(on);
      if (!on) tg.unlockOrientation();
    };
    const unsubscribe = tg.onFullscreenChange(onFs);
    onFs();
    return () => { unsubscribe(); tg.unlockOrientation(); void tg.exitFullscreen(); };
  }, []);

  // -------- actions
  const toggle = () => { const v = vid.current; if (!v) return; tg.haptic("light"); if (v.paused) v.play().catch(() => {}); else v.pause(); };
  const seekBy = (d: number) => { const v = vid.current; if (!v) return; v.currentTime = Math.max(0, Math.min(v.duration || Infinity, v.currentTime + d)); };
  const toggleFs = async () => {
    tg.haptic("light");
    if (tg.isFullscreen) { await tg.exitFullscreen(); setFs(tg.isFullscreen); return; }
    const el = root.current;
    if (!el) return;
    await tg.enterFullscreen(el);
    setFs(tg.isFullscreen);
    if (tg.isFullscreen && ar >= 1) void tg.lockLandscape(); // wide video: rotate to landscape; portrait video stays as the device is held
  };
  const togglePip = async () => {
    const v: any = vid.current; if (!v) return;
    try {
      if ((document as any).pictureInPictureElement) await (document as any).exitPictureInPicture();
      else if (v.requestPictureInPicture) await v.requestPictureInPicture();
      else if (v.webkitSetPresentationMode) v.webkitSetPresentationMode(v.webkitPresentationMode === "picture-in-picture" ? "inline" : "picture-in-picture");
    } catch { /* not allowed right now */ }
  };
  const pickLevel = (i: number) => {
    tg.haptic("select");
    if (hlsRef.current) hlsRef.current.currentLevel = i;
    if (dashRef.current) {
      const p = dashRef.current;
      if (i < 0) p.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: true } } } });
      else { p.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false } } } }); p.setQualityFor("video", i); }
    }
    setLevel(i); setSheet(null);
  };
  const pickTrack = (id: number) => {
    tg.haptic("select");
    const v = vid.current!;
    if (hlsRef.current) hlsRef.current.subtitleTrack = id;
    else if (dashRef.current) { dashRef.current.enableText(id >= 0); if (id >= 0) dashRef.current.setTextTrack(id); }
    else for (let i = 0; i < v.textTracks.length; i++) v.textTracks[i].mode = i === id ? "showing" : "disabled";
    setTrack(id); setSheet(null);
  };
  const pickSpeed = (s: number) => { tg.haptic("select"); if (vid.current) vid.current.playbackRate = s; setSpeed(s); setSheet(null); };
  const retry = () => { retries.current = 0; setError(null); setAttempt((a) => a + 1); };

  // -------- gestures: single tap toggles controls, double tap seeks 10s
  const onTap = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width;
    const side = x < 0.36 ? -1 : x > 0.64 ? 1 : 0;
    const now = Date.now(), t = tapRef.current;
    if (side !== 0 && t.side === side && now - t.t < 320) {
      window.clearTimeout(t.timer);
      t.t = 0;
      seekBy(side * 10);
      tg.haptic("light");
      setFx({ side: side < 0 ? "l" : "r", n: now });
      poke();
      return;
    }
    t.t = now; t.side = side;
    window.clearTimeout(t.timer);
    t.timer = window.setTimeout(() => { setShow((s) => { if (!s) { poke(); return true; } window.clearTimeout(hideTimer.current); return false; }); }, 320);
  };
  const clampPan = (x: number, y: number, z: number) => {
    const r = stageRef.current?.getBoundingClientRect();
    const mx = r ? ((z - 1) * r.width) / 2 : 0, my = r ? ((z - 1) * r.height) / 2 : 0;
    return { x: clamp(x, -mx, mx), y: clamp(y, -my, my) };
  };
  const resetView = () => { setZoom(1); setPan({ x: 0, y: 0 }); };
  const dist = () => { const [a, b] = [...ptrs.current.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    ptrs.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* noop */ }
    const g = gest.current;
    if (ptrs.current.size === 2) { g.d = dist(); g.z = zoom; g.moved = true; }
    else { g.moved = false; g.px = e.clientX; g.py = e.clientY; }
  };
  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!ptrs.current.has(e.pointerId)) return;
    ptrs.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const g = gest.current;
    if (ptrs.current.size === 2) {
      const z = clamp((g.z * dist()) / (g.d || 1), 1, 5);
      setZoom(z); setPan((p) => (z === 1 ? { x: 0, y: 0 } : clampPan(p.x, p.y, z)));
    } else if (zoom > 1) {
      const dx = e.clientX - g.px, dy = e.clientY - g.py;
      if (Math.abs(dx) + Math.abs(dy) > 2) g.moved = true;
      g.px = e.clientX; g.py = e.clientY;
      setPan((p) => clampPan(p.x + dx, p.y + dy, zoom));
    }
  };
  const onUp = (e: React.PointerEvent<HTMLDivElement>) => {
    ptrs.current.delete(e.pointerId);
    const g = gest.current;
    if (g.moved) { if (ptrs.current.size === 0) g.moved = false; return; }
    onTap(e);
  };
  useEffect(() => { if (!fx) return; const id = window.setTimeout(() => setFx(null), 560); return () => window.clearTimeout(id); }, [fx]);

  // -------- seek bar
  const seekRef = useRef<HTMLDivElement>(null);
  const ratioAt = (clientX: number) => { const r = seekRef.current!.getBoundingClientRect(); return Math.max(0, Math.min(1, (clientX - r.left) / r.width)); };
  const onSeekDown = (e: React.PointerEvent) => { (e.target as Element).setPointerCapture(e.pointerId); setDrag(ratioAt(e.clientX)); };
  const onSeekMove = (e: React.PointerEvent) => { if (drag !== null) setDrag(ratioAt(e.clientX)); };
  const onSeekUp = (e: React.PointerEvent) => {
    if (drag === null) return;
    const r = ratioAt(e.clientX); setDrag(null);
    if (vid.current && dur) { vid.current.currentTime = r * dur; setCur(r * dur); }
  };
  const close = () => { const v = vid.current; const p = embedProgress.current; if (p && isEmbed) onProgress(p.position, p.duration); else if (v && Number.isFinite(v.duration) && v.currentTime > 0) onProgress(v.currentTime, v.duration); onClose(); };
  const pct = dur ? ((drag !== null ? drag * dur : cur) / dur) * 100 : 0;
  const bufPct = dur ? (buffered / dur) * 100 : 0;
  const levelLabel = level < 0 ? "Auto" : levels.find((l) => l.index === level)?.label ?? "Auto";

  const title = pb.title || hostOf(pb.source_url);
  const below = (
    <div className="p-below">
      <div className="h clamp2">{title}</div>
      {pb.provider === "external_embed" ? <details className="meta" style={{ marginTop: 4 }}><summary>Source details</summary><div style={{ marginTop: 6 }}>{hostOf(pb.source_url)}</div></details> : <div className="meta" style={{ marginTop: 4 }}>{PROVIDER_LABEL[pb.provider] ?? pb.provider} · {hostOf(pb.source_url)}{dur ? ` · ${fmtTime(dur)}` : ""}</div>}
      {isEmbed && episodeNav && (onPrev || onNext) && (
        <div className="p-actions">
          <button className="btn ghost sm" disabled={!onPrev} onClick={() => { tg.haptic("light"); onPrev?.(); }}><SkipBack size={16} strokeWidth={1.75} fill="currentColor" />Previous</button>
          <button className="btn ghost sm" disabled={!onNext} onClick={() => { tg.haptic("light"); onNext?.(); }}>Next episode<SkipForward size={16} strokeWidth={1.75} fill="currentColor" /></button>
        </div>
      )}
      <div className="p-actions">
        <button className="btn ghost sm" onClick={onToggleSave}><Bookmark size={16} strokeWidth={1.75} fill={saved ? "currentColor" : "none"} />{saved ? "Saved" : "Save"}</button>
        <button className="btn ghost sm" onClick={() => setSheet("report")}><Flag size={16} strokeWidth={1.75} />Report</button>
      </div>
    </div>
  );

  if (isEmbed) {
    return (
      <div className={`player embed${fs ? " fs" : ""}`} ref={root}>
        <div className="p-top embed-top" style={{ background: "#000" }}>
          <button className="p-btn" onClick={close} aria-label="Close"><ChevronDown size={26} strokeWidth={1.75} /></button>
          <div className="meta-block"><div className="t trunc">{title}</div><div className="meta trunc">{pb.provider === "external_embed" ? queueLabel || "" : `${queueLabel ? `${queueLabel} · ` : ""}${PROVIDER_LABEL[pb.provider]} player`}</div></div>
          <button className="p-btn" onClick={toggleFs} aria-label={fs ? "Exit fullscreen" : "Fullscreen"}>{fs ? <Minimize size={22} strokeWidth={1.75} /> : <Maximize size={22} strokeWidth={1.75} />}</button>
        </div>
        {fs && <button className="p-btn embed-exit-fs" onClick={toggleFs} aria-label="Exit fullscreen"><Minimize size={22} strokeWidth={1.75} /></button>}
        <div className="stage"><iframe ref={iframe} key={attempt} onLoad={() => { setFrameLoaded(true); command({ action: "hello" }); }} src={pb.src} title={title} sandbox={pb.provider === "external_embed" ? "allow-scripts allow-same-origin allow-presentation" : undefined} allow={pb.provider === "external_embed" ? "autoplay; fullscreen; picture-in-picture" : "autoplay; fullscreen; picture-in-picture; encrypted-media; clipboard-write"} allowFullScreen referrerPolicy={pb.provider === "external_embed" ? "no-referrer" : "strict-origin-when-cross-origin"} /></div>
        {pb.provider === "external_embed" && <div className="p-below">
          <div className="meta">If the player stays blank, the source may prohibit embedding, the link may have expired, or Telegram may not support its media format. Request a fresh, authorized embed link.</div>
          <div className="p-actions"><button className="btn ghost sm" onClick={() => { setBridgeReady(false); setFrameLoaded(false); setAttempt((n) => n + 1); }}><RotateCcw size={16} />Reload player</button></div>
          {!frameLoaded && <div className="meta" role="status">Loading player…</div>}
          {bridgeReady && <div className="bridge-controls">
            <div className="meta">{fmtTime(cur)} / {dur ? fmtTime(dur) : "--:--"}</div>
            <input aria-label="Playback position" type="range" min={0} max={dur || 1} step={1} value={Math.min(cur, dur || 1)} disabled={!dur} onChange={(e) => command({ action: "seek", time: Number(e.target.value) })} />
            <div className="p-actions"><button className="btn ghost sm" onClick={() => command({ action: "play" })}><Play size={16} />Play</button><button className="btn ghost sm" onClick={() => command({ action: "pause" })}><Pause size={16} />Pause</button><button className="btn ghost sm" onClick={() => command({ action: "seek", time: 0 })}><RotateCcw size={16} />Start over</button></div>
          </div>}
        </div>}
        {below}
        {sheet === "report" && <ReportSheet onClose={() => setSheet(null)} onPick={(r) => { onReport(r); setSheet(null); }} />}
      </div>
    );
  }

  return (
    <div className={`player${fs ? " fs" : ""}`} ref={root} style={{ ["--ar" as string]: clamp(ar, 0.75, 2.4) }}>
      <div className="stage" ref={stageRef}>
        <video ref={vid} playsInline {...{ "webkit-playsinline": "true" }} preload="auto" poster={pb.thumbnail || undefined} crossOrigin={undefined} disablePictureInPicture={!canPip}
          style={{ ["--fit" as string]: fit, ["--zoom" as string]: zoom, ["--tx" as string]: `${pan.x}px`, ["--ty" as string]: `${pan.y}px` }} />
        <div className="tap-zone" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={(e) => { ptrs.current.delete(e.pointerId); }} />
        {zoom > 1.02 && <button className="zoom-pill" onClick={resetView}>{zoom.toFixed(1)}× · Reset</button>}
        {buffering && !error && <div className="spinner" aria-label="Buffering" />}
        {fx && <div key={fx.n} className={`p-center-fx ${fx.side}`}>{fx.side === "l" ? "−10s" : "+10s"}</div>}

        <div className={`p-layer${show && !error ? "" : " hide"}`}>
          <div className="p-top">
            <button className="p-btn" onClick={close} aria-label="Close player"><ChevronDown size={26} strokeWidth={1.75} /></button>
            <div className="meta-block">{!fs && <><div className="t trunc">{title}</div><div className="meta trunc">{queueLabel ? `${queueLabel} · ` : ""}{PROVIDER_LABEL[pb.provider] ?? pb.provider} · {hostOf(pb.source_url)}{res ? ` · ${res}` : ""}</div></>}</div>
            {tracks.length > 0 && <button className={`p-btn${track >= 0 ? " on" : ""}`} onClick={() => setSheet("subs")} aria-label="Subtitles"><Captions size={22} strokeWidth={1.75} /></button>}
            <button className={`p-btn${fit !== "contain" || zoom > 1 ? " on" : ""}`} onClick={() => setSheet("view")} aria-label="Aspect ratio and zoom"><Ratio size={22} strokeWidth={1.75} /></button>
            <button className="p-btn" onClick={() => setSheet("speed")} aria-label="Playback speed"><Gauge size={22} strokeWidth={1.75} /></button>
            <button className="p-btn" onClick={() => setSheet("quality")} aria-label="Quality"><Settings2 size={22} strokeWidth={1.75} /></button>
          </div>

          <div className="p-mid" style={onPrev || onNext ? { gap: 14 } : undefined}>
            {(onPrev || onNext) && <button className="p-btn" style={{ opacity: onPrev ? 1 : 0.35 }} disabled={!onPrev} onClick={() => { tg.haptic("light"); onPrev?.(); }} aria-label="Previous video"><SkipBack size={24} strokeWidth={1.75} fill="currentColor" /></button>}
            <button className="p-btn" style={{ width: 56, height: 56 }} onClick={() => { seekBy(-10); poke(); }} aria-label="Back 10 seconds"><RotateCcw size={28} strokeWidth={1.5} /></button>
            <button className="p-play" onClick={toggle} aria-label={playing ? "Pause" : "Play"}>{playing ? <Pause size={30} strokeWidth={0} fill="currentColor" /> : <Play size={30} strokeWidth={0} fill="currentColor" style={{ marginLeft: 3 }} />}</button>
            <button className="p-btn" style={{ width: 56, height: 56 }} onClick={() => { seekBy(10); poke(); }} aria-label="Forward 10 seconds"><RotateCw size={28} strokeWidth={1.5} /></button>
            {(onPrev || onNext) && <button className="p-btn" style={{ opacity: onNext ? 1 : 0.35 }} disabled={!onNext} onClick={() => { tg.haptic("light"); onNext?.(); }} aria-label="Next video"><SkipForward size={24} strokeWidth={1.75} fill="currentColor" /></button>}
          </div>

          <div className="p-bottom">
            <div className="p-row">
              <span className="p-time">{fmtTime(drag !== null ? drag * dur : cur)}</span>
              <div ref={seekRef} className={`seek${drag !== null ? " drag" : ""}`} onPointerDown={onSeekDown} onPointerMove={onSeekMove} onPointerUp={onSeekUp} onPointerCancel={() => setDrag(null)} role="slider" aria-label="Seek" aria-valuemin={0} aria-valuemax={Math.floor(dur)} aria-valuenow={Math.floor(cur)}>
                <div className="track"><div className="buf" style={{ width: `${bufPct}%` }} /><div className="cur" style={{ width: `${pct}%` }} /><div className="knob" style={{ left: `${pct}%` }} /></div>
              </div>
              <span className="p-time" style={{ textAlign: "right" }}>{dur ? fmtTime(dur) : "--:--"}</span>
            </div>
            <div className="p-row" style={{ marginTop: 2 }}>
              <div style={{ display: "flex", alignItems: "center" }}>
                <button className="p-btn" onClick={() => { if (vid.current) vid.current.muted = !muted; }} aria-label={muted ? "Unmute" : "Mute"}>{muted || volume === 0 ? <VolumeX size={22} strokeWidth={1.75} /> : <Volume2 size={22} strokeWidth={1.75} />}</button>
                <input className="vol" type="range" min={0} max={1} step={0.05} value={muted ? 0 : volume} aria-label="Volume"
                  onChange={(e) => { const x = Number(e.target.value); if (vid.current) { vid.current.volume = x; vid.current.muted = x === 0; } }} />
              </div>
              <span className="meta" style={{ color: "rgba(245,245,247,.7)" }}>{levelLabel}{speed !== 1 ? ` · ${speed}×` : ""}</span>
              <div style={{ display: "flex" }}>
                {canPip && <button className={`p-btn${pip ? " on" : ""}`} onClick={togglePip} aria-label="Picture in picture"><PictureInPicture2 size={22} strokeWidth={1.75} /></button>}
                <button className="p-btn" onClick={toggleFs} aria-label={fs ? "Exit fullscreen" : "Fullscreen"}>{fs ? <Minimize size={22} strokeWidth={1.75} /> : <Maximize size={22} strokeWidth={1.75} />}</button>
              </div>
            </div>
          </div>
        </div>

        {error && (
          <div className="p-error">
            <div>
              <b>Can't play this video</b>
              <p>{error}</p>
              <div style={{ display: "flex", gap: 10, justifyContent: "center" }}>
                {!pb.mixed_content && <button className="btn sm" onClick={retry}>Try again</button>}
                <button className="btn ghost sm" onClick={onClose}>Close</button>
              </div>
            </div>
          </div>
        )}
      </div>
      {below}

      {sheet === "quality" && (
        <Sheet title="Quality" onClose={() => setSheet(null)}>
          <button className="opt" onClick={() => pickLevel(-1)}>Auto{level < 0 && <span>✓</span>}</button>
          {levels.map((l) => <button key={l.index} className="opt" onClick={() => pickLevel(l.index)}>{l.label}{level === l.index && <span>✓</span>}</button>)}
          {!levels.length && <p className="meta" style={{ padding: "10px 4px" }}>This source offers a single quality.</p>}
        </Sheet>
      )}
      {sheet === "view" && (
        <Sheet title="Picture" onClose={() => setSheet(null)}>
          {([["contain", "Fit", "Whole video, nothing cropped"], ["cover", "Fill", "Fills the screen, edges may be cropped"], ["fill", "Stretch", "Stretches to the screen"]] as [Fit, string, string][]).map(([k, l, h]) => (
            <button key={k} className="opt" onClick={() => { tg.haptic("select"); setFit(k); resetView(); setSheet(null); }}><span>{l}<span className="meta" style={{ display: "block" }}>{h}</span></span>{fit === k && <span>✓</span>}</button>))}
          <button className="opt" onClick={() => { resetView(); setSheet(null); }}><span>Reset zoom<span className="meta" style={{ display: "block" }}>Pinch on the video to zoom, drag to move</span></span>{zoom > 1 && <span>{zoom.toFixed(1)}×</span>}</button>
        </Sheet>
      )}
      {sheet === "speed" && (
        <Sheet title="Playback speed" onClose={() => setSheet(null)}>
          {SPEEDS.map((s) => <button key={s} className="opt" onClick={() => pickSpeed(s)}>{s === 1 ? "Normal" : `${s}×`}{speed === s && <span>✓</span>}</button>)}
        </Sheet>
      )}
      {sheet === "subs" && (
        <Sheet title="Subtitles" onClose={() => setSheet(null)}>
          <button className="opt" onClick={() => pickTrack(-1)}>Off{track < 0 && <span>✓</span>}</button>
          {tracks.map((t) => <button key={t.id} className="opt" onClick={() => pickTrack(t.id)}>{t.label}{track === t.id && <span>✓</span>}</button>)}
        </Sheet>
      )}
      {sheet === "report" && <ReportSheet onClose={() => setSheet(null)} onPick={(r) => { onReport(r); setSheet(null); }} />}
    </div>
  );
}

function ReportSheet({ onClose, onPick }: { onClose: () => void; onPick: (r: string) => void }) {
  return (
    <Sheet title="Report this video" onClose={onClose}>
      {REASONS.map(([k, l]) => <button key={k} className="opt" onClick={() => onPick(k)}>{l}</button>)}
    </Sheet>
  );
}
