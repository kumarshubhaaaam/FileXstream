import { api } from "./api";
import { fmtWait } from "./format";
import type { AdNetwork, AdsConfig, AdStatus } from "./types";

/*
 * Two ad networks, rotated by the SERVER (Monetag -> Tads -> Monetag ...; max 5 of each per rolling 24 h).
 * The app never decides which network is next: /api/ads/start answers with the network and a one-time ymid,
 * and /api/ads/claim re-checks the cap before it grants any free video.
 */
type Handler = (arg?: unknown) => Promise<unknown>;
let handler: Handler | null = null;
let handlerZone = "";

const sleep = <T,>(ms: number, v: T) => new Promise<T>((r) => setTimeout(() => r(v), ms));
const report = (e: "requested" | "completed" | "failed" | "skipped", n: AdNetwork) => { api.adEvent(e, n).catch(() => {}); };

// ------------------------------------------------------------------ Monetag
async function getHandler(zone: string): Promise<Handler> {
  if (handler && handlerZone === zone) return handler;
  const mod = await import("monetag-tg-sdk");
  handler = mod.default(zone);
  handlerZone = zone;
  return handler;
}

async function showMonetag(cfg: AdsConfig, ymid: string): Promise<void> {
  const show = await getHandler(cfg.zone_id);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const opts = { ymid, requestVar: "unlock" };
  const run = show(cfg.format === "pop" ? { type: "pop", ...opts } : opts);
  run.catch(() => {}); // a late rejection after the timeout must not surface as an unhandled error
  await Promise.race([
    run,
    new Promise((_, rej) => { timer = setTimeout(() => rej(new Error("ad timeout")), cfg.timeout_s * 1000); }),
  ]).finally(() => clearTimeout(timer));
}

// ------------------------------------------------------------------ Tads.me (fullscreen widget, rewarded)
const TADS_SRC = "https://w.tads.me/widget.js";
let tadsScript: Promise<void> | null = null;
let tadsCtl: TadsController | null = null;
let tadsKey = "";
let waiter: { done: () => void; fail: (e: Error) => void } | null = null; // the ad being shown right now

function loadTads(): Promise<void> {
  if (window.tads?.init) return Promise.resolve();
  if (!tadsScript) {
    tadsScript = new Promise<void>((res, rej) => {
      const s = document.createElement("script");
      s.src = TADS_SRC; s.async = true;
      s.onload = () => res();
      s.onerror = () => { tadsScript = null; s.remove(); rej(new Error("tads script")); };
      document.head.appendChild(s);
    });
  }
  return tadsScript;
}

async function tadsReady(): Promise<void> {
  await loadTads();
  for (let i = 0; i < 40 && !window.tads?.init; i++) await sleep(100, null);
  if (!window.tads?.init) throw new Error("tads not ready");
}

function tadsController(cfg: AdsConfig): TadsController {
  const key = `${cfg.tads_widget_id}:${cfg.tads_debug}`;
  if (tadsCtl && tadsKey === key) return tadsCtl;
  // The callbacks are wired once and routed to whichever ad is currently waiting.
  tadsCtl = window.tads!.init({
    widgetId: Number(cfg.tads_widget_id),
    type: "fullscreen",
    debug: cfg.tads_debug,
    onShowReward: () => waiter?.done(),                          // user watched the ad
    onAdsNotFound: () => waiter?.fail(new Error("no ads")),      // nothing to show right now
  });
  tadsKey = key;
  return tadsCtl;
}

async function showTads(cfg: AdsConfig): Promise<void> {
  await tadsReady();
  const ctl = tadsController(cfg);
  await new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => end(() => reject(new Error("ad timeout"))), cfg.timeout_s * 1000);
    const end = (fn: () => void) => { clearTimeout(timer); waiter = null; fn(); };
    waiter = { done: () => end(resolve), fail: (e) => end(() => reject(e)) };
    try { ctl.showAd().catch((e) => waiter?.fail(e instanceof Error ? e : new Error(String(e)))); }
    catch (e) { waiter?.fail(e instanceof Error ? e : new Error(String(e))); }
  });
}

/** Warm the SDKs as soon as the config arrives, so the ad starts instantly when the user taps the button. */
export function preloadAds(cfg?: AdsConfig | null) {
  if (!cfg) return;
  if (cfg.networks.includes("monetag") && cfg.zone_id) getHandler(cfg.zone_id).catch(() => {});
  if (cfg.networks.includes("tads")) loadTads().catch(() => {});
}

export interface UnlockResult { ok: boolean; credits: number; message: string; status?: AdStatus | null }

export const limitMessage = (st: { reset_at?: number | null } | null | undefined) =>
  `Daily ad limit reached. Next ad in ${fmtWait(st?.reset_at)}.`;

/**
 * Runs when the user taps "Watch 1 ad to unlock N videos" (ads never start on their own).
 * Flow: server picks the network + ymid -> show that network's ad -> server turns the ymid into free videos.
 * If the picked network has no ad to show (fails within a few seconds), the other network is tried once.
 * The server grants the videos and enforces the 5 + 5 per 24 h cap, so none of this can be faked here.
 */
export async function unlockWithAd(cfg: AdsConfig, current: number): Promise<UnlockResult> {
  const fail = (message: string, status?: AdStatus | null): UnlockResult => ({ ok: false, credits: current, message, status });
  let skip = "";
  for (let attempt = 0; attempt < 2; attempt++) {
    let start: Awaited<ReturnType<typeof api.adStart>> | null = null;
    try { start = await api.adStart(skip); } catch { /* handled below */ }
    if (!start) return fail("Couldn't start the ad. Please try again.");
    if (start.limit) return fail(limitMessage(start), start as AdStatus);
    if (!start.ymid || !start.network) return fail(attempt ? "No ad available right now. Please try again in a moment." : "Couldn't start the ad. Please try again.");
    const { ymid, network } = start;
    report("requested", network);
    const t0 = Date.now();
    try {
      if (network === "tads") await showTads(cfg); else await showMonetag(cfg, ymid);
    } catch {
      report("failed", network);
      // The ad never really showed (no inventory / script blocked): try the other network once.
      // A failure after a few seconds means the user closed it, so do not throw a second ad at them.
      if (attempt === 0 && Date.now() - t0 < 6000 && cfg.networks.length > 1) { skip = network; continue; }
      return fail("No ad available right now. Please try again in a moment.");
    }
    report("completed", network);
    return claim(cfg, ymid, network, current);
  }
  return fail("No ad available right now. Please try again in a moment.");
}

async function claim(cfg: AdsConfig, ymid: string, network: AdNetwork, current: number): Promise<UnlockResult> {
  // In strict mode the server waits for the network's server-to-server confirmation, which can arrive a few seconds later.
  for (let i = 0; i < 10; i++) {
    try {
      const r = await api.adClaim(ymid);
      if (r.status === "granted") return { ok: true, credits: r.credits, message: `${r.videos ?? cfg.videos_per_ad} free videos unlocked`, status: r.ads };
      if (r.status === "claimed") return { ok: r.credits > 0, credits: r.credits, message: "Already unlocked" };
      if (r.status === "limit") return { ok: false, credits: r.credits, message: limitMessage(r.ads), status: r.ads };
      if (r.status !== "pending" && r.status !== "too_fast") return { ok: false, credits: r.credits, message: "Couldn't unlock. Please watch the ad again." };
    } catch { /* retry */ }
    await sleep(1500, null);
  }
  return { ok: false, credits: current, message: network === "tads" ? "The ad couldn't be confirmed. Please try again." : "The ad couldn't be confirmed. Please try again." };
}
