import { api } from "./api";
import type { AdsConfig } from "./types";

type Handler = (arg?: unknown) => Promise<unknown>;
let handler: Handler | null = null;
let handlerZone = "";

const KEY = "fx_ads";
interface State { count: number; last: number }
const load = (): State => { try { return { count: 0, last: 0, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { count: 0, last: 0 }; } };
const save = (s: State) => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode */ } };
const report = (e: "requested" | "completed" | "failed" | "skipped") => { api.adEvent(e).catch(() => {}); };

async function getHandler(zone: string): Promise<Handler> {
  if (handler && handlerZone === zone) return handler;
  const mod = await import("monetag-tg-sdk");
  handler = mod.default(zone);
  handlerZone = zone;
  return handler;
}

/** Warm the SDK as soon as the config arrives, so the ad appears instantly on the first watch. */
export function preloadAds(cfg?: AdsConfig | null) {
  if (cfg?.zone_id) getHandler(cfg.zone_id).catch(() => {});
}

/**
 * One ad per watch, controlled from the admin panel (every N watches, cooldown, format).
 * Never throws and never blocks playback for longer than the admin-set timeout: if the ad
 * fails, has no fill or is closed, the video simply starts.
 */
export async function showWatchAd(cfg?: AdsConfig | null): Promise<void> {
  if (!cfg?.zone_id) return;
  const st = load();
  st.count += 1;
  const due = st.count % Math.max(1, cfg.every_n) === 0;
  const cooling = cfg.cooldown_s > 0 && Date.now() - st.last < cfg.cooldown_s * 1000;
  if (!due || cooling) { save(st); report("skipped"); return; }
  report("requested");
  try {
    const show = await getHandler(cfg.zone_id);
    await Promise.race([
      cfg.format === "pop" ? show("pop") : show(),
      new Promise((_, rej) => setTimeout(() => rej(new Error("ad timeout")), cfg.timeout_s * 1000)),
    ]);
    st.last = Date.now(); save(st); report("completed");
  } catch {
    save(st); report("failed");
  }
}
