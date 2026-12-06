import { Bookmark, History, Lock, Home as HomeIcon, User, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import Logo from "./components/Logo";
import { Sheet } from "./components/ui";
import { api, ApiError } from "./lib/api";
import { preloadAds, unlockWithAd } from "./lib/ads";
import { fmtWait } from "./lib/format";
import { prepareMega, prepareMegaItem } from "./lib/mega";
import { tg } from "./lib/tg";
import { DEFAULT_PREFS, type AdStatus, type AppConfig, type Me, type Playback, type PlaylistItem, type Prefs, type VideoItem } from "./lib/types";
import ImageViewer from "./player/ImageViewer";
import Player from "./player/Player";
import Home from "./screens/Home";
import { HistoryScreen, SavedScreen } from "./screens/Lists";
import Playlist from "./screens/Playlist";
import Profile from "./screens/Profile";

type Tab = "home" | "history" | "saved" | "profile";
const TABS: { id: Tab; label: string; icon: typeof HomeIcon }[] = [
  { id: "home", label: "Home", icon: HomeIcon },
  { id: "history", label: "History", icon: History },
  { id: "saved", label: "Saved", icon: Bookmark },
  { id: "profile", label: "Profile", icon: User },
];

function applyTheme(pref: Prefs["theme"]) {
  const mode = pref === "auto" ? tg.colorScheme : pref;
  document.documentElement.dataset.theme = mode;
  // chrome colour comes from the theme token so Telegram's header and bottom bar always match the app background
  tg.setChrome(getComputedStyle(document.documentElement).getPropertyValue("--chrome-bg").trim() || (mode === "dark" ? "#000000" : "#f5f5f6"));
}

export default function App() {
  const [tab, setTab] = useState<Tab>("home");
  const [me, setMe] = useState<Me | null>(null);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [history, setHistory] = useState<VideoItem[] | null>(null);
  const [saved, setSaved] = useState<VideoItem[] | null>(null);
  const [playback, setPlayback] = useState<Playback | null>(null);
  const [playlist, setPlaylist] = useState<Playback | null>(null); // an opened Mega folder (kind "playlist")
  const [prepId, setPrepId] = useState<string | null>(null);        // file of the folder being opened
  const [viewer, setViewer] = useState<number | null>(null);        // index into the folder's images
  const [busy, setBusy] = useState(false);
  const [toastMsg, setToastMsg] = useState("");
  const [fatal, setFatal] = useState("");
  const [credits, setCredits] = useState(0);
  const [gate, setGate] = useState<string | null>(null); // link waiting for an ad ("" = opened from the banner)
  const [unlocking, setUnlocking] = useState(false);
  const [adStatus, setAdStatus] = useState<AdStatus | null>(null); // ads left today (rotation cap)
  const toastTimer = useRef(0);
  const initialUrl = useRef(new URLSearchParams(location.search).get("u") ?? "").current;

  const toast = useCallback((m: string) => {
    setToastMsg(m);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToastMsg(""), 2600);
  }, []);

  const loadLists = useCallback(async () => {
    try {
      const [h, s] = await Promise.all([api.history(), api.saved()]);
      setHistory(h); setSaved(s);
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) setFatal(e.message);
    }
  }, []);

  // boot
  useEffect(() => {
    tg.ready();
    applyTheme("auto");
    (async () => {
      try {
        const [cfg, user] = await Promise.all([api.config(), api.me()]);
        setConfig(cfg); configRef.current = cfg; preloadAds(cfg.ads); setMe(user); setCredits(user.credits ?? 0); setPrefs({ ...DEFAULT_PREFS, ...user.prefs });
        if (cfg.ads) api.adStatus().then(setAdStatus).catch(() => {});
        applyTheme(user.prefs?.theme ?? "auto");
        loadLists();
      } catch (e) {
        setFatal(e instanceof ApiError ? e.message : "Couldn't reach File XStream. Please try again.");
      }
    })();
    const onTheme = () => applyTheme(prefsRef.current.theme);
    (window as any).Telegram?.WebApp?.onEvent?.("themeChanged", onTheme);
    return () => (window as any).Telegram?.WebApp?.offEvent?.("themeChanged", onTheme);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const configRef = useRef<AppConfig | null>(null);
  const creditsRef = useRef(0);
  useEffect(() => { creditsRef.current = credits; }, [credits]);
  const prefsRef = useRef(prefs);
  useEffect(() => { prefsRef.current = prefs; applyTheme(prefs.theme); }, [prefs]);

  // Telegram back button: player -> image viewer -> folder playlist -> home
  useEffect(() => {
    tg.onBack(playback ? () => setPlayback(null) : viewer !== null ? () => setViewer(null) : playlist ? () => setPlaylist(null) : null);
  }, [playback, viewer, playlist]);

  const perAd = config?.ads?.videos_per_ad ?? 0;
  const adsUsedUp = !!config?.ads && adStatus !== null && adStatus.left <= 0; // today's ad limit is reached

  // Files of an opened Mega folder: no /api/resolve here, so the whole folder stays at the one credit it cost to open.
  const playVideo = useCallback(async (pl: Playback, it: PlaylistItem) => {
    setPrepId(it.id);
    try {
      setPlayback(await prepareMegaItem(pl, it));
      tg.haptic("success");
    } catch (e) {
      tg.haptic("error");
      toast(e instanceof ApiError ? e.message : "Couldn't open this video");
    } finally { setPrepId(null); }
  }, [toast]);

  const openFolderItem = useCallback((pl: Playback, it: PlaylistItem) => {
    if (it.type === "image") {
      const i = (pl.items ?? []).filter((x) => x.type === "image").findIndex((x) => x.id === it.id);
      if (i >= 0) { tg.haptic("light"); setViewer(i); }
    } else void playVideo(pl, it);
  }, [playVideo]);

  const stream = useCallback(async (url: string, skipGate = false) => {
    const ads = configRef.current?.ads;
    if (ads && !skipGate && creditsRef.current <= 0) { setGate(url); return; } // no free videos left: offer the ad button
    setBusy(true);
    try {
      let pb = await api.resolve(url);
      if (pb.credits !== undefined) setCredits(pb.credits);
      if (pb.kind === "playlist") { // Mega folder: show the playlist; every file in it plays without another credit
        setPlaylist(pb); setViewer(null);
        tg.haptic("success");
        if (ads && pb.credits !== undefined && pb.credits > 0) toast(`${pb.credits} more video${pb.credits === 1 ? "" : "s"} free`);
        const first = pb.start ? (pb.items ?? []).find((x) => x.id === pb.start) : undefined;
        if (first) openFolderItem(pb, first); // link pointed at one file of the folder (e.g. reopened from History)
        return;
      }
      if (pb.provider === "mega") pb = await prepareMega(pb); // becomes a plain native stream in the same player
      setPlayback(pb);
      tg.haptic("success");
      if (ads && pb.credits !== undefined && pb.credits > 0) toast(`${pb.credits} more video${pb.credits === 1 ? "" : "s"} free`);
    } catch (e) {
      tg.haptic("error");
      if (e instanceof ApiError && e.code === "ad_required") { setCredits(0); setGate(url); }
      else toast(e instanceof ApiError ? e.message : "Something went wrong");
    } finally { setBusy(false); }
  }, [toast, openFolderItem]);

  const unlock = async () => {
    const ads = configRef.current?.ads;
    if (!ads || unlocking || adsUsedUp) return;
    tg.haptic("medium");
    setUnlocking(true);
    const r = await unlockWithAd(ads, creditsRef.current);
    setUnlocking(false);
    setCredits(r.credits);
    if (r.status) setAdStatus(r.status);
    toast(r.message);
    if (r.ok) {
      tg.haptic("success");
      const pending = gate;
      setGate(null);
      creditsRef.current = r.credits; // so the pending video is not gated again before React re-renders
      if (pending) stream(pending, true);
    } else tg.haptic("error");
  };

  // auto-open a link handed over by the bot (?u=...)
  const handed = useRef(false);
  useEffect(() => { if (initialUrl && me && !handed.current) { handed.current = true; stream(initialUrl); } }, [initialUrl, me, stream]);

  const openItem = (v: VideoItem) => stream(v.url);

  const onProgress = useCallback((position: number, duration: number) => {
    if (!playback) return;
    api.progress({ url: playback.source_url, title: playback.title, thumbnail: playback.thumbnail, provider: playback.provider, position, duration }).catch(() => {});
  }, [playback]);

  // embedded providers expose no progress, so record the play itself
  useEffect(() => {
    if (playback?.kind === "embed") api.progress({ url: playback.source_url, title: playback.title, thumbnail: playback.thumbnail, provider: playback.provider, position: 0, duration: playback.duration }).catch(() => {});
  }, [playback]);

  const closePlayer = () => { setPlayback(null); loadLists(); };

  // previous / next video of the opened folder, while one of its videos is playing
  const queue = (playlist?.items ?? []).filter((x) => x.type === "video");
  const qi = playlist && playback ? queue.findIndex((x) => x.key === playback.key) : -1;
  const goQueue = (d: number) => { const t = queue[qi + d]; if (playlist && t) void playVideo(playlist, t); };
  const hasPrev = qi > 0, hasNext = qi >= 0 && qi < queue.length - 1;
  const images = (playlist?.items ?? []).filter((x) => x.type === "image");

  const isSaved = !!playback && !!saved?.some((s) => s.key === playback.key);
  const toggleSave = async () => {
    if (!playback) return;
    tg.haptic("light");
    try {
      if (isSaved) { await api.unsave(playback.key); setSaved((s) => (s ?? []).filter((x) => x.key !== playback.key)); toast("Removed from Saved"); }
      else {
        await api.save({ url: playback.source_url, title: playback.title, thumbnail: playback.thumbnail, provider: playback.provider, duration: playback.duration });
        setSaved(await api.saved()); toast("Saved");
      }
    } catch { toast("Couldn't update Saved"); }
  };

  const changePrefs = (p: Prefs) => { setPrefs(p); api.setPrefs(p).catch(() => toast("Couldn't save preference")); };
  const clearHistory = async () => {
    if (!(await tg.confirm("Clear your entire watch history?"))) return;
    try { await api.clearHistory(); setHistory([]); toast("History cleared"); } catch { toast("Couldn't clear history"); }
  };

  if (fatal) return <div className="center-screen"><div><div className="wordmark" style={{ justifyContent: "center", marginBottom: 14 }}><Logo size={48} />File XStream</div><p className="sub">{fatal}</p></div></div>;
  if (config?.maintenance) return <div className="center-screen"><div><Wrench size={28} strokeWidth={1.5} style={{ margin: "0 auto 14px", color: "var(--text-2)" }} /><h1 className="h-title" style={{ marginBottom: 8 }}>Under maintenance</h1><p className="sub">{config.maintenance_message}</p></div></div>;

  return (
    <div className="app">
      <main className="scroll" key={tab}>
        {tab === "home" && <Home me={me} config={config} credits={credits} unlocking={unlocking} adStatus={adStatus} onUnlock={unlock} history={history} saved={saved} initialUrl={initialUrl} busy={busy} onStream={stream} onOpen={openItem} goto={setTab} toast={toast} />}
        {tab === "history" && <HistoryScreen items={history} onOpen={openItem} onClear={clearHistory}
          onRemove={async (v) => { setHistory((h) => (h ?? []).filter((x) => x.key !== v.key)); api.removeHistory(v.key).catch(() => {}); }} />}
        {tab === "saved" && <SavedScreen items={saved} onOpen={openItem}
          onRemove={async (v) => { setSaved((s) => (s ?? []).filter((x) => x.key !== v.key)); api.unsave(v.key).catch(() => {}); toast("Removed from Saved"); }} />}
        {tab === "profile" && <Profile me={me} prefs={prefs} onChange={changePrefs} onClearHistory={clearHistory} />}
      </main>

      <nav className="tabbar" aria-label="Main">
        {TABS.map(({ id, label, icon: I }) => (
          <button key={id} className="tab" aria-current={tab === id ? "page" : undefined} onClick={() => { tg.haptic("select"); setTab(id); }}>
            <I size={22} strokeWidth={tab === id ? 2 : 1.6} />{label}
          </button>
        ))}
      </nav>

      {playlist && (
        <Playlist pl={playlist} nowKey={playback?.key} busyId={prepId} onPlay={(it) => openFolderItem(playlist, it)}
          onPlayAll={() => { const f = queue.find((x) => !x.finished) ?? queue[0]; if (f) void playVideo(playlist, f); }}
          onClose={() => { setPlaylist(null); setViewer(null); }} />
      )}
      {playlist && viewer !== null && images[viewer] && (
        <ImageViewer pl={playlist} images={images} index={viewer} onIndex={setViewer} onClose={() => setViewer(null)} />
      )}
      {playback && (
        <Player key={playback.key + playback.src} pb={playback} prefs={prefs} saved={isSaved} onToggleSave={toggleSave} onClose={closePlayer}
          onPrev={hasPrev ? () => goQueue(-1) : undefined} onNext={hasNext ? () => goQueue(1) : undefined}
          onEnded={hasNext && prefs.autoplay ? () => goQueue(1) : undefined}
          queueLabel={qi >= 0 && queue.length > 1 ? `${qi + 1} / ${queue.length}` : undefined}
          onProgress={onProgress}
          onFail={(error) => api.failure({ url: playback.source_url, provider: playback.provider, error }).catch(() => {})}
          onReport={(reason) => { api.reportContent({ url: playback.source_url, title: playback.title, reason, note: "" }).then(() => toast("Thanks, we'll review it")).catch(() => toast("Couldn't send report")); }} />
      )}
      {gate !== null && config?.ads && (
        <Sheet title="Unlock free videos" onClose={() => !unlocking && setGate(null)}>
          <p className="sub" style={{ marginBottom: 4 }}>
            {adsUsedUp ? "You've used all of today's free-video ads. Come back later for more." : `Watch one short ad and enjoy ${perAd} video${perAd === 1 ? "" : "s"} for free.`}
          </p>
          <button className="btn block" onClick={unlock} disabled={unlocking || adsUsedUp}>
            <Lock size={17} strokeWidth={2} />{unlocking ? "Loading ad…" : adsUsedUp ? `Daily limit reached · next ad in ${fmtWait(adStatus?.reset_at)}` : `Watch 1 ad to unlock ${perAd} video${perAd === 1 ? "" : "s"}`}
          </button>
          {adStatus && !adsUsedUp && <p className="sub" style={{ fontSize: 13, textAlign: "center" }}>{adStatus.left} of {adStatus.cap} ads left today</p>}
        </Sheet>
      )}
      {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
    </div>
  );
}
