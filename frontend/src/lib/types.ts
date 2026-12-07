export interface Prefs {
  theme: "auto" | "light" | "dark";
  quality: string; // "auto" | "720p" ...
  speed: number;
  autoplay: boolean;
}

export interface Me {
  id: number;
  first_name: string;
  last_name: string;
  username: string;
  photo_url: string;
  created_at: number;
  prefs: Prefs;
  credits?: number;
}

export interface VideoItem {
  key: string;
  url: string;
  title: string;
  thumbnail: string;
  provider: string;
  duration: number;
  position?: number;
  finished?: boolean;
  updated_at?: number;
  saved_at?: number;
}

/** One video or image inside a Mega folder link (the folder itself is resolved once = one credit). */
export interface PlaylistItem {
  id: string;        // Mega node handle
  name: string;
  path: string;      // sub-folder path inside the folder ("" = top level)
  type: "video" | "image";
  size: number;
  mime: string;
  nk: string;        // this file's own key (base64url, 32 bytes): stream + thumbnail decryption happen in the browser
  th: string;        // thumbnail handle ("" = Mega has none)
  url: string;       // per-file link, used for history / saved
  key: string;       // per-file history key
  proxy?: string;    // server relay for clients without service workers
  position?: number; // resume point from history
  duration?: number;
  finished?: boolean;
}

export interface Playback {
  key: string;
  provider: string;
  kind: "native" | "hls" | "dash" | "embed" | "playlist";
  src: string;
  source_url: string;
  title: string;
  thumbnail: string;
  duration: number;
  mixed_content: boolean;
  resume_at: number;
  credits?: number; // free videos left (only when ads are on)
  proxy?: string; // mega only: server fallback stream URL (clients without service workers)
  mime?: string; // mega only
  // Mega folder (kind "playlist")
  items?: PlaylistItem[];
  folder_id?: string;
  start?: string; // file handle to open straight away (link pointed at one file of the folder)
  videos?: number;
  images?: number;
  total?: number;
  truncated?: boolean;
}

export interface ProviderInfo {
  id: string;
  name: string;
  enabled: boolean;
}

export type AdNetwork = "monetag" | "tads";

export interface AdsConfig {
  zone_id: string;            // Monetag zone ("" when Monetag is off)
  format: "interstitial" | "pop";
  videos_per_ad: number;
  timeout_s: number;
  networks: AdNetwork[];      // active networks, in rotation order
  daily_cap: number;          // max ads per network per rolling 24 h (fixed on the server)
  tads_widget_id: string;     // Tads fullscreen widget ("" when Tads is off)
  tads_debug: boolean;
}

/** Ads this user may still watch today. */
export interface AdStatus {
  left: number;
  cap: number;
  reset_at: number | null;    // unix seconds: when the next slot opens (only when left = 0)
  networks: Record<string, { used: number; left: number; reset_at: number | null }>;
}

export interface AppConfig {
  maintenance: boolean;
  maintenance_message: string;
  providers: ProviderInfo[];
  announcements: { id: string; title: string; body: string }[];
  ads?: AdsConfig | null;
  discover?: { movies: boolean; series: boolean; img_base: string }; // Popular sections switched on (admin + TMDB key)
}

// ---- Popular Movies & Series (metadata from TMDB; playback only through the authorized streaming source)
export type MediaKind = "movie" | "tv";
export type CatalogSection = MediaKind | "upcoming";

export interface MediaCard {
  id: number;
  kind: MediaKind;
  title: string;
  year: number;
  date?: string;
  upcoming?: boolean;
  release_pending?: boolean;
  poster: string;                       // TMDB image path, sized with img()
  rating: number | null;
  rating_src: "" | "imdb" | "tmdb";     // the score is only labelled IMDb when it really is the IMDb rating
}

export interface FeaturedCard extends MediaCard { backdrop: string; overview: string }
export interface CatalogRail { items: MediaCard[]; total: number; updated_at: number }
export interface HomeCatalog { configured: boolean; imdb: boolean; movies: CatalogRail | null; upcoming?: CatalogRail | null; series: CatalogRail | null; featured: FeaturedCard[]; error: string }
export interface CatalogPage { items: MediaCard[]; page: number; pages: number; total: number }

export interface SeasonInfo { number: number; name: string; episodes: number; year: number; poster: string }
export interface Progress { position: number; duration: number; finished: boolean; started: boolean }

export interface Episode extends Progress {
  number: number;
  name: string;
  overview: string;
  still: string;
  runtime: number;      // minutes, 0 = unknown
  air_date: string;
  aired: boolean;
  url: string;          // playback link ("" when no authorized source)
  playable: boolean;
}

export interface SeasonData { number: number; name: string; episodes: Episode[]; available: boolean; reason: string }

export interface ResumePoint extends Progress { season: number; episode: number; after_finished: boolean; url: string }

export interface TitleDetail {
  id: number;
  kind: MediaKind;
  title: string;
  tagline: string;
  overview: string;
  year: number;
  date: string;
  upcoming?: boolean;
  release_pending?: boolean;
  runtime: number;
  genres: string[];
  cast?: { id: number; name: string; character: string; profile: string }[];
  status: string;
  poster: string;
  backdrop: string;
  rating: number | null;
  rating_src: "" | "imdb" | "tmdb";
  imdb_id: string;
  seasons?: SeasonInfo[];
  season_count?: number;
  episode_count?: number;
  img_base: string;
  play: {
    available: boolean;
    reason: string;
    url?: string;                       // movie
    progress?: Progress;                // movie
    start?: { season: number; episode: number; url: string } | null;   // series
    resume?: ResumePoint | null;        // series
  };
}

/** What the player needs to step through episodes (Next / Previous). */
export interface EpisodeQueue { tvId: number; seriesTitle: string; seasons: SeasonInfo[]; season: number; episodes: Episode[]; poster: string }
export interface PlayMeta { title: string; thumbnail: string }

export const DEFAULT_PREFS: Prefs = { theme: "auto", quality: "auto", speed: 1, autoplay: true };
