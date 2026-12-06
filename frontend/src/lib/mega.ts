// Mega streaming glue. The heavy lifting (fetch ciphertext ranges, decrypt, answer <video> Range requests) happens
// in /mega-sw.js. Here we register it, hand it the link, and turn the Mega playback into a plain native stream, so
// the normal Player (and its theme, controls, seek bar, speed, PiP...) is used unchanged.
import { ApiError } from "./api";
import type { Playback } from "./types";

const SW_URL = "/mega-sw.js";
const sessions = new Map<string, { link: string; mime: string }>();
let ready: Promise<boolean> | null = null;
let listening = false;

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

async function register(): Promise<boolean> {
  try {
    if (!("serviceWorker" in navigator) || !window.isSecureContext) return false;
    const sw = navigator.serviceWorker;
    if (!listening) {
      listening = true;
      // After the browser restarts an idle worker it asks us which link belongs to a stream id.
      sw.addEventListener("message", (ev: MessageEvent) => {
        const d = ev.data;
        if (d?.type === "mega-need" && ev.ports[0]) ev.ports[0].postMessage(sessions.get(d.sid) ?? null);
      });
    }
    await sw.register(SW_URL, { scope: "/" });
    await Promise.race([sw.ready, sleep(6000)]);
    if (!sw.controller) {
      await Promise.race([new Promise<void>((r) => sw.addEventListener("controllerchange", () => r(), { once: true })), sleep(3000)]);
    }
    return !!sw.controller;
  } catch {
    return false;
  }
}

export function warmupMega(): void {
  if (!ready) ready = register();
}

interface OpenReply { ok: boolean; size?: number; code?: string; message?: string }

function openInWorker(sid: string, link: string, mime: string): Promise<OpenReply | null> {
  return new Promise((resolve) => {
    const ctl = navigator.serviceWorker.controller;
    if (!ctl) return resolve(null);
    const ch = new MessageChannel();
    const timer = window.setTimeout(() => resolve(null), 15000);
    ch.port1.onmessage = (ev) => { window.clearTimeout(timer); resolve(ev.data as OpenReply); };
    ctl.postMessage({ type: "mega-open", sid, link, mime }, [ch.port2]);
  });
}

const extFor = (mime: string) => (mime === "video/webm" ? "webm" : mime === "video/x-matroska" ? "mkv" : "mp4");

/** Turn a resolved Mega playback into a native stream the existing Player can play. */
export async function prepareMega(pb: Playback): Promise<Playback> {
  const mime = pb.mime || "video/mp4";
  warmupMega();
  if (await ready) {
    const sid = Math.random().toString(36).slice(2, 12);
    sessions.set(sid, { link: pb.src, mime });
    const r = await openInWorker(sid, pb.src, mime);
    if (r?.ok) return { ...pb, kind: "native", src: `/__mega/${sid}.${extFor(mime)}` };
    sessions.delete(sid);
    // definitive answers from Mega (removed, blocked, over its transfer limit): no point trying the server relay
    if (r && !r.ok && ["expired", "forbidden", "quota", "unsupported"].includes(r.code ?? "")) {
      throw new ApiError(422, r.message || "Mega could not provide this file", r.code);
    }
  }
  if (pb.proxy) return { ...pb, kind: "native", src: pb.proxy }; // server relay: older/iOS clients without service workers
  throw new ApiError(422, "This device can't stream Mega links here. Try Telegram on Android or Desktop.", "unsupported");
}
