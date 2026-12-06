import { api } from "./api";
import type { AdsConfig } from "./types";

type Handler = (arg?: unknown) => Promise<unknown>;
let handler: Handler | null = null;
let handlerZone = "";

const sleep = <T,>(ms: number, v: T) => new Promise<T>((r) => setTimeout(() => r(v), ms));
const report = (e: "requested" | "completed" | "failed" | "skipped") => { api.adEvent(e).catch(() => {}); };

async function getHandler(zone: string): Promise<Handler> {
  if (handler && handlerZone === zone) return handler;
  const mod = await import("monetag-tg-sdk");
  handler = mod.default(zone);
  handlerZone = zone;
  return handler;
}

/** Warm the SDK as soon as the config arrives, so the ad starts instantly when the user taps the button. */
export function preloadAds(cfg?: AdsConfig | null) {
  if (cfg?.zone_id) getHandler(cfg.zone_id).catch(() => {});
}

export interface UnlockResult { ok: boolean; credits: number; message: string }

/**
 * Runs when the user taps "Watch 1 ad to unlock N videos" (ads never start on their own).
 * Flow: ask the server for a ymid -> show the Monetag ad -> ask the server to turn that ymid into free videos.
 * The server grants the videos (and decides whether to wait for Monetag's postback), so they can't be faked here.
 */
export async function unlockWithAd(cfg: AdsConfig, current: number): Promise<UnlockResult> {
  report("requested");
  const fail = (message: string): UnlockResult => { report("failed"); return { ok: false, credits: current, message }; };
  let ymid: string | null = null;
  try { ymid = (await api.adStart()).ymid; } catch { /* handled below */ }
  if (!ymid) return fail("Couldn't start the ad. Please try again.");
  try {
    const show = await getHandler(cfg.zone_id);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const opts = { ymid, requestVar: "unlock" };
    const run = show(cfg.format === "pop" ? { type: "pop", ...opts } : opts);
    run.catch(() => {}); // a late rejection after the timeout must not surface as an unhandled error
    await Promise.race([
      run,
      new Promise((_, rej) => { timer = setTimeout(() => rej(new Error("ad timeout")), cfg.timeout_s * 1000); }),
    ]).finally(() => clearTimeout(timer));
  } catch {
    return fail("No ad available right now. Please try again in a moment.");
  }
  report("completed");
  // In strict mode the server waits for Monetag's postback, which can arrive a few seconds later.
  for (let i = 0; i < 8; i++) {
    try {
      const r = await api.adClaim(ymid);
      if (r.status === "granted") return { ok: true, credits: r.credits, message: `${r.videos ?? cfg.videos_per_ad} free videos unlocked` };
      if (r.status === "claimed") return { ok: r.credits > 0, credits: r.credits, message: "Already unlocked" };
      if (r.status !== "pending" && r.status !== "too_fast") return { ok: false, credits: r.credits, message: "Couldn't unlock. Please watch the ad again." };
    } catch { /* retry */ }
    await sleep(1500, null);
  }
  return { ok: false, credits: current, message: "The ad couldn't be confirmed. Please try again." };
}
