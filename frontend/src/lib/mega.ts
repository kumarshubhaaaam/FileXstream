// Mega streaming glue. The heavy lifting (fetch ciphertext ranges, decrypt, answer <video> Range requests) happens
// in /mega-sw.js. Here we register it, hand it the link, and turn the Mega playback into a plain native stream, so
// the normal Player (and its theme, controls, seek bar, speed, PiP...) is used unchanged.
//
// Folder links work the same way: the server lists the folder once (one credit); every file in it is then opened
// here by handle + key (prepareMegaItem), with no further API call and no further credit.
import { ApiError } from "./api";
import type { Playback, PlaylistItem } from "./types";

const SW_URL = "/mega-sw.js";
const API = "https://g.api.mega.co.nz/cs";

/** A file inside a folder link: folder handle, the file's handle and its own 32-byte key (base64url). */
export interface NodeRef { fh: string; nh: string; key: string }

const sessions = new Map<string, { link: string; mime: string; node?: NodeRef }>();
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

function openInWorker(sid: string, link: string, mime: string, node?: NodeRef): Promise<OpenReply | null> {
  return new Promise((resolve) => {
    const ctl = navigator.serviceWorker.controller;
    if (!ctl) return resolve(null);
    const ch = new MessageChannel();
    const timer = window.setTimeout(() => resolve(null), 15000);
    ch.port1.onmessage = (ev) => { window.clearTimeout(timer); resolve(ev.data as OpenReply); };
    ctl.postMessage({ type: "mega-open", sid, link, mime, node }, [ch.port2]);
  });
}

const EXT: Record<string, string> = {
  "video/webm": "webm", "video/x-matroska": "mkv", "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif",
  "image/webp": "webp", "image/bmp": "bmp", "image/avif": "avif",
};
const extFor = (mime: string) => EXT[mime] ?? "mp4";

/** Ask the worker to serve one Mega file; returns the same-origin URL the <video>/<img> can use. */
async function openStream(o: { link: string; node?: NodeRef; mime: string; proxy?: string }): Promise<string> {
  warmupMega();
  if (await ready) {
    const sid = Math.random().toString(36).slice(2, 12);
    sessions.set(sid, { link: o.link, mime: o.mime, node: o.node });
    const r = await openInWorker(sid, o.link, o.mime, o.node);
    if (r?.ok) return `/__mega/${sid}.${extFor(o.mime)}`;
    sessions.delete(sid);
    // definitive answers from Mega (removed, blocked, over its transfer limit): no point trying the server relay
    if (r && !r.ok && ["expired", "forbidden", "quota", "unsupported"].includes(r.code ?? "")) {
      throw new ApiError(422, r.message || "Mega could not provide this file", r.code);
    }
  }
  if (o.proxy) return o.proxy; // server relay: older/iOS clients without service workers
  throw new ApiError(422, "This device can't stream Mega links here. Try Telegram on Android or Desktop.", "unsupported");
}

/** Turn a resolved Mega playback into a native stream the existing Player can play. */
export async function prepareMega(pb: Playback): Promise<Playback> {
  const mime = pb.mime || "video/mp4";
  const src = await openStream({ link: pb.src, mime, proxy: pb.proxy });
  return { ...pb, kind: "native", src };
}

/** Open one file of an already-resolved folder. No API call to our server, so it never costs a credit. */
export async function prepareMegaItem(pl: Playback, it: PlaylistItem): Promise<Playback> {
  const src = await openStream({ link: "", node: { fh: pl.folder_id ?? "", nh: it.id, key: it.nk }, mime: it.mime, proxy: it.proxy });
  return {
    key: it.key, provider: "mega", kind: "native", src, source_url: it.url, title: it.name,
    thumbnail: "", // a blob: thumbnail must never reach history/saved, it dies with the page
    duration: it.duration ?? 0, mixed_content: false, resume_at: it.finished ? 0 : it.position ?? 0, mime: it.mime,
  };
}

// ------------------------------------------------------------------ thumbnails
// Mega keeps a small encrypted JPEG for most videos/images. We ask for it with the folder's context, decrypt it with
// the file's own key (AES-CBC, zero IV) and show it through a blob: URL. Best effort: no thumbnail -> placeholder icon.
function b64d(s: string): Uint8Array {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  const bin = atob(s), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** AES-CBC, zero IV, *no padding* (Mega's format). WebCrypto insists on PKCS#7, so we append the one padding block
 *  it expects: an empty message encrypted with IV = the last ciphertext block. */
export async function cbcDecryptNoPad(aesKey: Uint8Array, data: Uint8Array): Promise<Uint8Array> {
  const n = data.length - (data.length % 16);
  if (n < 16) return new Uint8Array(0);
  const key = await crypto.subtle.importKey("raw", aesKey as BufferSource, "AES-CBC", false, ["encrypt", "decrypt"]);
  const pad = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-CBC", iv: data.slice(n - 16, n) as BufferSource }, key, new Uint8Array(0)));
  const joined = new Uint8Array(n + pad.length);
  joined.set(data.subarray(0, n)); joined.set(pad, n);
  return new Uint8Array(await crypto.subtle.decrypt({ name: "AES-CBC", iv: new Uint8Array(16) }, key, joined));
}

const foldKey = (nk: string): Uint8Array => {
  const k = b64d(nk), out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) out[i] = k[i] ^ k[i + 16];
  return out;
};

async function megaApi(cmd: Record<string, unknown>, folder: string): Promise<any> {
  const r = await fetch(`${API}?id=${Math.floor(Math.random() * 1e9)}&n=${encodeURIComponent(folder)}`, {
    method: "POST", body: JSON.stringify([cmd]), credentials: "omit", // no custom Content-Type -> no CORS preflight
  });
  const j = await r.json();
  return Array.isArray(j) ? j[0] : j;
}

async function loadThumb(folder: string, it: PlaylistItem): Promise<string | null> {
  const res = await megaApi({ a: "ufa", fah: it.th, ssl: 1, r: 1 }, folder);
  const base = typeof res?.p === "string" ? res.p.replace(/^http:\/\//, "https://").replace(/\/+$/, "") : "";
  if (!/^https:\/\/[\w.-]+\.mega(?:\.co)?\.nz$/.test(base)) return null;
  const r = await fetch(`${base}/0`, { method: "POST", body: b64d(it.th) as BufferSource, credentials: "omit" });
  if (!r.ok) return null;
  const buf = new Uint8Array(await r.arrayBuffer());
  if (buf.length < 12) return null;
  const len = new DataView(buf.buffer, buf.byteOffset + 8, 4).getUint32(0, true); // [handle:8][length:4 LE][data]
  const plain = await cbcDecryptNoPad(foldKey(it.nk), buf.subarray(12, 12 + len));
  if (plain.length < 4) return null;
  return URL.createObjectURL(new Blob([plain as BlobPart], { type: "image/jpeg" }));
}

const thumbs = new Map<string, Promise<string | null>>();
let active = 0;
const waiting: (() => void)[] = [];
const MAX_THUMBS = 4; // a few at a time: keeps the phone and Mega's API calm on big folders

async function slot<T>(fn: () => Promise<T>): Promise<T> {
  if (active >= MAX_THUMBS) await new Promise<void>((r) => waiting.push(r));
  active++;
  try { return await fn(); } finally { active--; waiting.shift()?.(); }
}

/** Blob URL of the item's thumbnail, or null (none / failed). Cached per folder + file. */
export function megaThumb(folder: string, it: PlaylistItem): Promise<string | null> {
  if (!it.th || !folder) return Promise.resolve(null);
  const k = `${folder}:${it.id}`;
  let p = thumbs.get(k);
  if (!p) {
    p = slot(() => loadThumb(folder, it)).catch(() => null);
    thumbs.set(k, p);
    p.then((v) => { if (!v) thumbs.delete(k); }); // failures may be retried the next time the row shows up
  }
  return p;
}
