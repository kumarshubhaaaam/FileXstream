export function fmtTime(s: number): string {
  if (!isFinite(s) || s < 0) s = 0;
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60);
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? h + ":" : ""}${mm}:${String(sec).padStart(2, "0")}`;
}

export function timeAgo(ts?: number): string {
  if (!ts) return "";
  const d = Date.now() / 1000 - ts;
  if (d < 60) return "Just now";
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`;
  if (d < 86400 * 7) return `${Math.floor(d / 86400)}d ago`;
  return new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function hostOf(url: string): string {
  if (url.startsWith("fx://")) return ""; // a saved title, not a web link
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

export function isUrl(s: string): boolean {
  try { const u = new URL(s.trim()); return u.protocol === "http:" || u.protocol === "https:"; } catch { return false; }
}

export const PROVIDER_LABEL: Record<string, string> = {
  mp4: "MP4", webm: "WebM", mkv: "MKV", external_embed: "External", hls: "HLS", dash: "DASH", savefiles: "SaveFiles", mega: "Mega", youtube: "YouTube", vimeo: "Vimeo", hdplay4u: "HDPlay4u", movie: "Movie", tv: "Series",
};

/** "3h 12m" until a unix timestamp (seconds). */
export function fmtWait(ts: number | null | undefined): string {
  const d = Math.max(0, Math.ceil((ts ?? 0) - Date.now() / 1000));
  const h = Math.floor(d / 3600), m = Math.ceil((d % 3600) / 60);
  if (h >= 24) return "24h";
  return h ? `${h}h ${m === 60 ? 59 : m}m` : `${Math.max(1, m)}m`;
}

/** TMDB image URL. Sizes: poster w185/w342/w500, backdrop w300/w780, still w185/w300. */
export function img(base: string, path: string, size: string): string {
  return path && base ? `${base}/${size}${path}` : "";
}

export function fmtRuntime(min: number): string {
  if (!min || min < 1) return "";
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h}h${m ? ` ${m}m` : ""}` : `${m}m`;
}

export function fmtDate(iso: string): string {
  const d = iso ? new Date(`${iso}T00:00:00`) : null;
  return d && !isNaN(d.getTime()) ? d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "";
}

export const pad2 = (n: number) => String(n).padStart(2, "0");
export const epCode = (s: number, e: number) => `S${pad2(s)}E${pad2(e)}`;
export const kindLabel = (k: string) => (k === "tv" ? "Series" : "Movie");

/** fx://movie/603 or fx://tv/1396 (a title kept in Saved) -> [kind, id] */
export function parseTitleLink(url: string): ["movie" | "tv", number] | null {
  const m = /^fx:\/\/(movie|tv)\/(\d{1,9})$/.exec(url);
  return m ? [m[1] as "movie" | "tv", Number(m[2])] : null;
}
export const titleLink = (kind: string, id: number) => `fx://${kind}/${id}`;
