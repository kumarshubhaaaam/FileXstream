/** Cooperative protocol for a licensed player that implements FileXstream's v1 bridge.
 * Never reads an iframe DOM, bypasses frame policy, or guesses a playback URL. */
export const BRIDGE = "filexstream-player-v1";
export type EmbedEvent = { type: "ready" } | { type: "progress" | "ended"; position: number; duration: number };
export type EmbedCommand = { action: "hello" | "play" | "pause" } | { action: "seek"; time: number };
export function playerOrigin(src: string): string | null {
  try { const u = new URL(src); return u.protocol === "https:" && !u.username && !u.password ? u.origin : null; } catch { return null; }
}
export function readEmbedEvent(event: Pick<MessageEvent, "origin" | "source" | "data">, origin: string | null, source: MessageEventSource | null): EmbedEvent | null {
  if (!origin || !source || event.origin !== origin || event.source !== source) return null;
  const d = event.data;
  if (!d || typeof d !== "object" || d.protocol !== BRIDGE) return null;
  if (d.type === "ready") return { type: "ready" };
  if (d.type !== "progress" && d.type !== "ended") return null;
  if (typeof d.position !== "number" || typeof d.duration !== "number" || !Number.isFinite(d.position) || !Number.isFinite(d.duration) || d.duration <= 0 || d.duration > 604800 || d.position < 0 || d.position > d.duration + 1) return null;
  if (d.type === "ended" && d.position < d.duration * .95) return null;
  return { type: d.type, position: Math.min(d.position, d.duration), duration: d.duration };
}
export function sendEmbedCommand(target: Window | null | undefined, origin: string | null, command: EmbedCommand) {
  if (target && origin) target.postMessage({ protocol: BRIDGE, ...command }, origin);
}
