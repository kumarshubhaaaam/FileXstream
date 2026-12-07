import { Lock, Wrench } from "lucide-react";
import { CinemaHeader, CinemaDock, CinemaFooter } from "./components/CinemaShell";
import { useCallback, useEffect, useRef, useState } from "react";
import Logo from "./components/Logo";
import { Sheet } from "./components/ui";
import { api, ApiError } from "./lib/api";
import { preloadAds, unlockWithAd } from "./lib/ads";
import { epCode, fmtWait, img, parseTitleLink, titleLink } from "./lib/format";
import { prepareMega, prepareMegaItem } from "./lib/mega";
import { tg } from "./lib/tg";
import { DEFAULT_PREFS, type AdStatus, type AppConfig, type EpisodeQueue, type HomeCatalog, type CatalogSection, type MediaCard, type MediaKind, type Me, type PlayMeta, type Playback, type PlaylistItem, type Prefs, type TitleDetail, type VideoItem } from "./lib/types";
import ImageViewer from "./player/ImageViewer";
import Player from "./player/Player";
import Browse from "./screens/Browse";
import Home from "./screens/Home";
import { HistoryScreen, SavedScreen } from "./screens/Lists";
import Playlist from "./screens/Playlist";
import Profile from "./screens/Profile";
import Title from "./screens/Title";
import { Sorry } from "./components/media";

type Tab = "home" | "history" | "saved" | "profile";

function applyTheme(pref: Prefs["theme"]) {
  const mode = pref === "auto" ? tg.colorScheme : pref;
  document.documentElement.dataset.theme = mode;
  tg.setChrome(mode === "dark" ? "#08080b" : "#f5f5f7");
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
  const [catalog, setCatalog] = useState<HomeCatalog | null>(null);   // Popular Movies & Series (homepage)
  const [catalogError, setCatalogError] = useState("");
  const [browse, setBrowse] = useState<CatalogSection | null>(null);          // "See all" list
  const [title, setTitle] = useState<{ kind: MediaKind; id: number } | null>(null); // open movie / series page
  const [epq, setEpq] = useState<EpisodeQueue | null>(null);             // episodes around the one playing (Next / Previous)
  const [tick, setTick] = useState(0);                                   // bumps when the player closes: progress is re-read
  const gateMeta = useRef<PlayMeta | undefined>(undefined);
  const [sorry, setSorry] = useState<string | null>(null);              // title that could not be played (friendly message)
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

  const loadCatalog = useCallback(async () => {
    setCatalogError("");
    try { setCatalog(await api.discoverHome()); } catch (e) { setCatalogError(e instanceof ApiError ? e.message : "Movies and series couldn't be loaded."); }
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
        if (cfg.discover?.movies || cfg.discover?.series) void loadCatalog();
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

  // Playback has its own accessible close button; hide duplicate native Back.
  useEffect(() => {
    tg.onBack(playback ? null : viewer !== null ? () => setViewer(null) : title ? closeTitle : browse ? () => setBrowse(null) : playlist ? () => setPlaylist(null) : null);
  }, [playback, viewer, playlist, title, browse]); // eslint-disable-line react-hooks/exhaustive-deps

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

  // `meta` (from the Movies & Series pages / History) only replaces the title and thumbnail shown and saved for the play
  const stream = useCallback(async (url: string, skipGate = false, meta?: PlayMeta) => {
    const ads = configRef.current?.ads;
    if (ads && !skipGate && creditsRef.current <= 0) { gateMeta.current = meta; setGate(url); return; } // no free videos left: offer the ad button
    setBusy(true);
    try {
      let pb = await api.resolve(url);
      if (meta && pb.kind !== "playlist") pb = { ...pb, title: meta.title || pb.title, thumbnail: meta.thumbnail || pb.thumbnail };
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
      if (e instanceof ApiError && e.code === "ad_required") { setCredits(0); gateMeta.current = meta; setGate(url); }
      else if (meta && e instanceof ApiError && ![401, 429].includes(e.status)) setSorry(meta.title.split(" · ")[0]); // a title / episode from the Movies & Series pages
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
      if (pending) stream(pending, true, gateMeta.current);
    } else tg.haptic("error");
  };

  // auto-open a link handed over by the bot (?u=...)
  const handed = useRef(false);
  useEffect(() => { if (initialUrl && me && !handed.current) { handed.current = true; stream(initialUrl); } }, [initialUrl, me, stream]);

  const openItem = (v: VideoItem) => {
    const t = parseTitleLink(v.url);
    if (t) { setTitle({ kind: t[0], id: t[1] }); return; }              // a saved movie / series opens its page
    // a movie / episode keeps the title and picture it was given on its page
    stream(v.url, false, v.provider === "hdplay4u" && v.title ? { title: v.title, thumbnail: v.thumbnail } : undefined);
  };
  const openCard = (c: Pick<MediaCard, "kind" | "id">) => { tg.haptic("light"); setTitle({ kind: c.kind, id: c.id }); };
  const closeTitle = () => { setTitle(null); setEpq(null); };
  const playFromTitle = (url: string, meta: PlayMeta, queue?: EpisodeQueue) => { setEpq(queue ?? null); void stream(url, false, meta); };

  const titleSaved = (kind: string, id: number) => !!saved?.some((x) => x.url === titleLink(kind, id));
  const toggleTitleSave = async (d: TitleDetail) => {
    tg.haptic("light");
    const url = titleLink(d.kind, d.id), cur = saved?.find((x) => x.url === url);
    try {
      if (cur) { await api.unsave(cur.key); setSaved((s) => (s ?? []).filter((x) => x.key !== cur.key)); toast("Removed from Saved"); }
      else {
        await api.save({ url, title: d.title, thumbnail: img(d.img_base, d.backdrop || d.poster, d.backdrop ? "w300" : "w342"), provider: d.kind, duration: 0 });
        setSaved(await api.saved()); toast("Saved");
      }
    } catch { toast("Couldn't update Saved"); }
  };

  const onProgress = useCallback((position: number, duration: number) => {
    if (!playback) return;
    api.progress({ url: playback.source_url, title: playback.title, thumbnail: playback.thumbnail, provider: playback.provider, position, duration }).catch(() => {});
  }, [playback]);

  // Legacy embeds can record an open; cooperative external players report actual progress. Never zero an existing resume position.
  useEffect(() => {
    if (playback?.kind === "embed" && playback.provider !== "external_embed" && !playback.resume_at) api.progress({ url: playback.source_url, title: playback.title, thumbnail: playback.thumbnail, provider: playback.provider, position: 0, duration: playback.duration }).catch(() => {});
  }, [playback]);

  const closePlayer = () => { setPlayback(null); loadLists(); setTick((n) => n + 1); };

  // Next / Previous episode: neighbours in the season, then the adjacent season (loaded on demand)
  const epIdx = epq && playback ? epq.episodes.findIndex((e) => e.url === playback.source_url) : -1;
  const realSeasons = (epq?.seasons ?? []).filter((x) => x.number > 0);
  const sIdx = epq ? realSeasons.findIndex((x) => x.number === epq.season) : -1;
  const hasEp = (dir: 1 | -1) => {
    if (!epq || epIdx < 0) return false;
    if (epq.episodes[epIdx + dir]) return !!epq.episodes[epIdx + dir].playable;
    return sIdx >= 0 && !!realSeasons[sIdx + dir];
  };
  const goEpisode = async (dir: 1 | -1) => {
    if (!epq || epIdx < 0 || busy) return;
    let q = epq, target = q.episodes[epIdx + dir];
    if (!target) {
      const ns = realSeasons[sIdx + dir];
      if (!ns) return;
      setBusy(true);
      try { const sd = await api.discoverSeason(q.tvId, ns.number); q = { ...q, season: ns.number, episodes: sd.episodes }; target = dir > 0 ? sd.episodes[0] : sd.episodes[sd.episodes.length - 1]; }
      catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't load the next season"); return; }
      finally { setBusy(false); }
    }
    if (!target || !target.playable) { if (target && !target.aired) toast("That episode hasn't aired yet"); else setSorry(q.seriesTitle); return; }
    setEpq(q);
    await stream(target.url, false, { title: `${q.seriesTitle} · ${epCode(q.season, target.number)}${target.name ? ` · ${target.name}` : ""}`,
      thumbnail: img(configRef.current?.discover?.img_base ?? "", target.still, "w300") });
  };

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

  const scrollRef = useRef<HTMLElement>(null);
  const linkRequested = useRef(false);
  const top = () => scrollRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  const selectTab = (next: Tab) => { tg.haptic("select"); setTab(next); if (next === tab) top(); };
  const openBrowse = (section: CatalogSection) => { tg.haptic("light"); setBrowse(section); };
  const openSearch = () => openBrowse(config?.discover?.movies ? "movie" : "tv");
  const openLink = () => { if (tab === "home") document.getElementById("open-media-link")?.scrollIntoView({ behavior: "smooth", block: "center" }); else { linkRequested.current = true; setTab("home"); } };
  useEffect(() => { if (tab === "home" && linkRequested.current) { linkRequested.current = false; document.getElementById("open-media-link")?.scrollIntoView({ block: "center" }); } }, [tab]);
  useEffect(() => { const handle = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && (config?.discover?.movies || config?.discover?.series) && !playback && !title && !viewer && !playlist) { e.preventDefault(); setBrowse(config?.discover?.movies ? "movie" : "tv"); } }; window.addEventListener("keydown", handle); return () => window.removeEventListener("keydown", handle); }, [config, playback, title, viewer, playlist]);
  const shell = { tab, me, movies: !!config?.discover?.movies, series: !!config?.discover?.series, onTab: selectTab, onBrowse: openBrowse, onSearch: openSearch, onLink: openLink, onTop: top };

  if (fatal) return <div className="center-screen"><div><div className="wordmark" style={{ justifyContent: "center", marginBottom: 14 }}><Logo size={48} />File XStream</div><p className="sub">{fatal}</p></div></div>;
  if (config?.maintenance) return <div className="center-screen"><div><Wrench size={28} strokeWidth={1.5} style={{ margin: "0 auto 14px", color: "var(--text-2)" }} /><h1 className="h-title" style={{ marginBottom: 8 }}>Under maintenance</h1><p className="sub">{config.maintenance_message}</p></div></div>;

  return (
    <div className="app cinema-app">
      <CinemaHeader {...shell} />
      <main className={`scroll cinema-scroll ${tab === "home" ? "cinema-home-scroll" : ""}`} key={tab} ref={scrollRef}>
        {tab === "home" && <Home me={me} config={config} credits={credits} unlocking={unlocking} adStatus={adStatus} onUnlock={unlock} history={history} catalog={catalog} catalogError={catalogError} onRetryCatalog={loadCatalog} initialUrl={initialUrl} busy={busy} onStream={(u) => stream(u)} onOpen={openItem} onOpenTitle={openCard} onSeeAll={setBrowse} goto={setTab} toast={toast} />}
        {tab === "history" && <HistoryScreen items={history} onOpen={openItem} onClear={clearHistory}
          onRemove={async (v) => { setHistory((h) => (h ?? []).filter((x) => x.key !== v.key)); api.removeHistory(v.key).catch(() => {}); }} />}
        {tab === "saved" && <SavedScreen items={saved} onOpen={openItem}
          onRemove={async (v) => { setSaved((s) => (s ?? []).filter((x) => x.key !== v.key)); api.unsave(v.key).catch(() => {}); toast("Removed from Saved"); }} />}
        {tab === "profile" && <Profile me={me} prefs={prefs} onChange={changePrefs} onClearHistory={clearHistory} />}
        <CinemaFooter {...shell}/>
      </main>
      <CinemaDock {...shell}/>


      {sorry !== null && (
        <Sheet title="Not available" onClose={() => setSorry(null)}>
          <Sorry name={sorry} />
          <button className="btn block" style={{ marginTop: 14 }} onClick={() => setSorry(null)}>OK</button>
        </Sheet>
      )}
      {browse && <Browse key={browse} kind={browse} base={config?.discover?.img_base ?? ""} onOpen={openCard} onClose={() => setBrowse(null)} sections={([...(shell.movies ? ["movie", "upcoming"] : []), ...(shell.series ? ["tv"] : [])] as CatalogSection[])} onSection={setBrowse} />}
      {title && (
        <Title key={`${title.kind}${title.id}`} kind={title.kind} id={title.id} tick={tick} nowUrl={playback?.source_url} saved={titleSaved(title.kind, title.id)}
          onToggleSave={toggleTitleSave} onPlay={playFromTitle} onClose={closeTitle} />
      )}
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
          onPrev={epIdx >= 0 ? (hasEp(-1) ? () => void goEpisode(-1) : undefined) : hasPrev ? () => goQueue(-1) : undefined}
          onNext={epIdx >= 0 ? (hasEp(1) ? () => void goEpisode(1) : undefined) : hasNext ? () => goQueue(1) : undefined}
          onEnded={epIdx >= 0 ? (hasEp(1) && prefs.autoplay ? () => void goEpisode(1) : undefined) : hasNext && prefs.autoplay ? () => goQueue(1) : undefined}
          queueLabel={epIdx >= 0 && epq ? `${epCode(epq.season, epq.episodes[epIdx].number)} · ${epIdx + 1} / ${epq.episodes.length}` : qi >= 0 && queue.length > 1 ? `${qi + 1} / ${queue.length}` : undefined}
          episodeNav={epIdx >= 0}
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
