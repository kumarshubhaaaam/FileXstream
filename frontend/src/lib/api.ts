import { tg } from "./tg";
import type { AdNetwork, AdStatus, AppConfig, CatalogPage, CatalogSection, HomeCatalog, MediaKind, Me, Playback, Prefs, SeasonData, TitleDetail, VideoItem } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string, public code = "") {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = res.statusText, code = "";
    try {
      const j = await res.json();
      const d = j.detail;
      if (typeof d === "string") msg = d;
      else if (d?.message) { msg = d.message; code = d.code ?? ""; }
      else if (Array.isArray(d)) msg = "Invalid request";
    } catch { /* non-JSON */ }
    throw new ApiError(res.status, msg, code);
  }
  return res.json() as Promise<T>;
}

const authed = <T,>(method: string, path: string, body?: unknown) => {
  const h: Record<string, string> = { Authorization: `tma ${tg.initData}` };
  const dev = new URLSearchParams(location.search).get("dev");
  if (dev) h["X-Dev-User"] = dev; // honoured by the server only when APP_ENV=development
  return request<T>(method, path, body, h);
};

export const api = {
  config: () => request<AppConfig>("GET", "/api/config"),
  me: () => authed<Me>("GET", "/api/me"),
  setPrefs: (p: Prefs) => authed<Prefs>("PUT", "/api/me/prefs", p),
  resolve: (url: string) => authed<Playback>("POST", "/api/resolve", { url }),
  history: () => authed<VideoItem[]>("GET", "/api/history"),
  progress: (v: { url: string; title: string; thumbnail: string; provider: string; position: number; duration: number }) =>
    authed("POST", "/api/history/progress", v),
  clearHistory: () => authed("DELETE", "/api/history"),
  removeHistory: (key: string) => authed("DELETE", `/api/history/${key}`),
  saved: () => authed<VideoItem[]>("GET", "/api/saved"),
  save: (v: { url: string; title: string; thumbnail: string; provider: string; duration: number }) => authed<{ key: string }>("POST", "/api/saved", v),
  unsave: (key: string) => authed("DELETE", `/api/saved/${key}`),
  failure: (v: { url: string; provider: string; error: string }) => authed("POST", "/api/report/failure", v),
  adStart: (skip = "") => authed<{ ymid: string | null; network: AdNetwork | null; limit: boolean } & Partial<AdStatus>>("POST", `/api/ads/start${skip ? `?skip=${skip}` : ""}`),
  adStatus: () => authed<AdStatus | null>("GET", "/api/ads/status"),
  adClaim: (ymid: string) => authed<{ status: string; credits: number; videos?: number; ads?: AdStatus }>("POST", "/api/ads/claim", { ymid }),
  adEvent: (event: "requested" | "completed" | "failed" | "skipped", network: AdNetwork) => authed("POST", "/api/ads/event", { event, network }),
  discoverHome: () => authed<HomeCatalog>("GET", "/api/discover/home"),
  discoverList: (kind: CatalogSection, page: number) => authed<CatalogPage>("GET", `/api/discover/list/${kind}?page=${page}&limit=24`),
  discoverTitle: (kind: MediaKind, id: number) => authed<TitleDetail>("GET", `/api/discover/title/${kind}/${id}`),
  discoverSeason: (id: number, season: number) => authed<SeasonData>("GET", `/api/discover/tv/${id}/season/${season}`),
  reportContent: (v: { url: string; title: string; reason: string; note: string }) => authed("POST", "/api/report/content", v),
};

// ---- Admin
let adminToken = sessionStorage.getItem("fx_admin") ?? "";
export const adminApi = {
  get hasToken() { return !!adminToken; },
  setToken(t: string) { adminToken = t; t ? sessionStorage.setItem("fx_admin", t) : sessionStorage.removeItem("fx_admin"); },
  call<T>(method: string, path: string, body?: unknown) {
    return request<T>(method, `/api/admin${path}`, body, { Authorization: `Bearer ${adminToken}` });
  },
  login: (username: string, password: string) =>
    request<{ token: string }>("POST", "/api/admin/login", { username, password }),
};
