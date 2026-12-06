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
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

export function isUrl(s: string): boolean {
  try { const u = new URL(s.trim()); return u.protocol === "http:" || u.protocol === "https:"; } catch { return false; }
}

export const PROVIDER_LABEL: Record<string, string> = {
  mp4: "MP4", webm: "WebM", hls: "HLS", dash: "DASH", savefiles: "SaveFiles", mega: "Mega", youtube: "YouTube", vimeo: "Vimeo", hdplay4u: "HDPlay4u",
};

/** "3h 12m" until a unix timestamp (seconds). */
export function fmtWait(ts: number | null | undefined): string {
  const d = Math.max(0, Math.ceil((ts ?? 0) - Date.now() / 1000));
  const h = Math.floor(d / 3600), m = Math.ceil((d % 3600) / 60);
  if (h >= 24) return "24h";
  return h ? `${h}h ${m === 60 ? 59 : m}m` : `${Math.max(1, m)}m`;
}
