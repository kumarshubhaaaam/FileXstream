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
}

export const DEFAULT_PREFS: Prefs = { theme: "auto", quality: "auto", speed: 1, autoplay: true };
