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

export interface Playback {
  key: string;
  provider: string;
  kind: "native" | "hls" | "dash" | "embed";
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
}

export interface ProviderInfo {
  id: string;
  name: string;
  enabled: boolean;
}

export interface AdsConfig {
  zone_id: string;
  format: "interstitial" | "pop";
  videos_per_ad: number;
  timeout_s: number;
}

export interface AppConfig {
  maintenance: boolean;
  maintenance_message: string;
  providers: ProviderInfo[];
  announcements: { id: string; title: string; body: string }[];
  ads?: AdsConfig | null;
}

export const DEFAULT_PREFS: Prefs = { theme: "auto", quality: "auto", speed: 1, autoplay: true };
