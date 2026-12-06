// Offline test of the Mega service worker logic: a fake Mega (API + ranged storage) serves ciphertext made with
// Node's own AES-CTR, and the worker's responses must decrypt back to the original bytes.
// Run: node --test frontend/tests/mega-sw.test.mjs
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { createCipheriv, randomBytes } from "node:crypto";

// package.json has "type": "module", so the classic-script worker loads as ESM here and publishes itself on globalThis.
await import("../public/mega-sw.js");
const sw = globalThis.__megaSW;

const key = Buffer.from(Array.from({ length: 32 }, (_, i) => i + 1));
const aes = Buffer.alloc(16); for (let i = 0; i < 16; i++) aes[i] = key[i] ^ key[i + 16];
const nonce = key.subarray(16, 24);
const b64u = (b) => Buffer.from(b).toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const LINK = `https://mega.nz/file/AbCdEfGh#${b64u(key)}`;

const plain = randomBytes(5 * 1024 * 1024 + 37);
const cipher = createCipheriv("aes-128-ctr", aes, Buffer.concat([nonce, Buffer.alloc(8)])).update(plain);

let gets, apiCalls, opts;
function resetMega(o = {}) { gets = []; apiCalls = 0; opts = o; sw.sessions.clear(); }
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.startsWith("https://g.api.mega.co.nz/cs")) {
    apiCalls++;
    return Response.json([{ g: `http://gfs1.userstorage.mega.co.nz/dl/tok${apiCalls}`, s: cipher.length }]);
  }
  const m = /\/dl\/(tok\d+)\/(\d+)-(\d+)$/.exec(url);
  if (!m) return new Response("nope", { status: 404 });
  gets.push(url);
  if (opts.expireFirst && m[1] === "tok1") return new Response("", { status: 403 });
  const s = +m[2]; let e = +m[3]; if (opts.exclusive) e -= 1;
  return new Response(cipher.subarray(s, e + 1));
};

const req = (range, method = "GET") => new Request("https://app.example/__mega/s1.mp4", { method, headers: range ? { Range: range } : {} });
const readAll = async (res) => Buffer.from(await res.arrayBuffer());
async function boot(o) { resetMega(o); const r = await sw.open({ sid: "s1", link: LINK, mime: "video/mp4" }); assert.equal(r.ok, true); assert.equal(r.size, cipher.length); }

test("link parsing: new, legacy, bad", () => {
  const a = sw.parseLink(LINK), b = sw.parseLink(`https://mega.co.nz/#!AbCdEfGh!${b64u(key)}`);
  assert.equal(a.id, "AbCdEfGh"); assert.deepEqual(Buffer.from(a.aesKey), aes); assert.deepEqual(Buffer.from(a.nonce), nonce);
  assert.deepEqual(a, b);
  for (const bad of ["https://mega.nz/file/AbCdEfGh", "https://mega.nz/file/AbCdEfGh#short", "https://x.com/a"]) assert.throws(() => sw.parseLink(bad));
});

test("range parsing", () => {
  assert.equal(sw.parseRange(null, 100), null);
  assert.deepEqual(sw.parseRange("bytes=0-", 100), [0, 99]);
  assert.deepEqual(sw.parseRange("bytes=90-500", 100), [90, 99]);
  assert.deepEqual(sw.parseRange("bytes=-10", 100), [90, 99]);
  for (const b of ["bytes=100-", "bytes=50-10", "bytes=-0", "bytes=a-b"]) assert.equal(sw.parseRange(b, 100), "bad", b);
});

test("bytes=0- returns the whole file, decrypted, as 206", async () => {
  await boot();
  const res = await sw.handle("s1", req("bytes=0-"));
  assert.equal(res.status, 206);
  assert.equal(res.headers.get("content-range"), `bytes 0-${plain.length - 1}/${plain.length}`);
  assert.equal(res.headers.get("content-length"), String(plain.length));
  assert.ok((await readAll(res)).equals(plain));
  assert.equal(apiCalls, 1, "one API call per stream, not per request");
});

test("unaligned, tail, suffix and single-byte ranges", async () => {
  await boot();
  const n = plain.length;
  for (const [s, e] of [[5, 99], [17, 1_200_000], [1_048_575, 3_000_001], [n - 10, n - 1], [123, 123], [4_194_300, n - 1]]) {
    const res = await sw.handle("s1", req(`bytes=${s}-${e}`));
    assert.equal(res.status, 206);
    assert.ok((await readAll(res)).equals(plain.subarray(s, e + 1)), `${s}-${e}`);
  }
  const suffix = await sw.handle("s1", req("bytes=-1000"));
  assert.ok((await readAll(suffix)).equals(plain.subarray(n - 1000)));
});

test("no Range header -> 200 full body; HEAD -> headers only; bad range -> 416", async () => {
  await boot();
  const full = await sw.handle("s1", req(null));
  assert.equal(full.status, 200);
  assert.ok((await readAll(full)).equals(plain));
  const head = await sw.handle("s1", req(null, "HEAD"));
  assert.equal(head.status, 200); assert.equal(head.headers.get("accept-ranges"), "bytes");
  const bad = await sw.handle("s1", req(`bytes=${plain.length + 5}-`));
  assert.equal(bad.status, 416);
});

test("exclusive-end quirk on Mega's side is auto-corrected", async () => {
  await boot({ exclusive: true });
  const res = await sw.handle("s1", req("bytes=100-2000000"));
  assert.ok((await readAll(res)).equals(plain.subarray(100, 2_000_001)));
});

test("expired (403) download URL is refreshed transparently", async () => {
  await boot({ expireFirst: true });
  const before = apiCalls;
  const res = await sw.handle("s1", req("bytes=0-700000"));
  assert.ok((await readAll(res)).equals(plain.subarray(0, 700_001)));
  assert.ok(apiCalls > before, "asked Mega for a new URL");
});

test("seeking away cancels in-flight downloads", async () => {
  await boot();
  const res = await sw.handle("s1", req("bytes=0-"));
  const reader = res.body.getReader();
  await reader.read();
  await reader.cancel();
  await new Promise((r) => setTimeout(r, 50));
  const n = gets.length;
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(gets.length, n, "no further chunk requests after cancel");
  assert.ok(n < 12, `only a few chunks were requested (${n})`);
});

test("worker restart: unknown stream id is recovered from the page", async () => {
  resetMega();
  globalThis.self = { clients: { matchAll: async () => [{ postMessage: (msg, [port]) => { assert.equal(msg.type, "mega-need"); port.postMessage({ link: LINK, mime: "video/mp4" }); } }] } };
  const res = await sw.handle("s1", req("bytes=0-99999"));
  assert.ok((await readAll(res)).equals(plain.subarray(0, 100_000)));
  delete globalThis.self;
});

test("unknown stream id with no page -> 410", async () => {
  resetMega();
  globalThis.self = { clients: { matchAll: async () => [] } };
  await assert.rejects(() => sw.handle("zzz", req("bytes=0-")), (e) => e.status === 410);
  delete globalThis.self;
});

test("open() reports Mega errors with a code (e.g. removed link)", async () => {
  resetMega();
  const real = globalThis.fetch;
  globalThis.fetch = async () => Response.json([-9]);
  const r = await sw.open({ sid: "x", link: LINK, mime: "video/mp4" });
  globalThis.fetch = real;
  assert.equal(r.ok, false); assert.equal(r.code, "expired");
});

// ---- files inside a Mega FOLDER link: same streaming, but the API call is made in the folder's context
test("folder node: API call carries n=<folder> and the node handle; stream decrypts with the node key", async () => {
  resetMega();
  const seen = [];
  const inner = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).startsWith("https://g.api.mega.co.nz/cs")) seen.push({ url: String(url), body: JSON.parse(init.body)[0] });
    return inner(url, init);
  };
  const node = { fh: "FoLdEr01", nh: "EpIsOd10", key: b64u(key) };
  const r = await sw.open({ sid: "s1", mime: "video/mp4", node });
  assert.equal(r.ok, true); assert.equal(r.size, cipher.length);
  assert.match(seen[0].url, /[?&]n=FoLdEr01(&|$)/);
  assert.deepEqual(seen[0].body, { a: "g", g: 1, ssl: 1, n: "EpIsOd10" });
  const res = await sw.handle("s1", req("bytes=1000-2500000"));
  assert.equal(res.status, 206);
  assert.ok((await readAll(res)).equals(plain.subarray(1000, 2_500_001)));
  globalThis.fetch = inner;
});

test("folder node: a plain file link still uses p= and no folder context", async () => {
  resetMega();
  const seen = [];
  const inner = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).startsWith("https://g.api.mega.co.nz/cs")) seen.push({ url: String(url), body: JSON.parse(init.body)[0] });
    return inner(url, init);
  };
  await sw.open({ sid: "s1", link: LINK, mime: "video/mp4" });
  assert.doesNotMatch(seen[0].url, /[?&]n=/);
  assert.equal(seen[0].body.p, "AbCdEfGh");
  globalThis.fetch = inner;
});

test("folder node: bad references are rejected before any network call", () => {
  for (const bad of [null, {}, { fh: "short", nh: "EpIsOd10", key: b64u(key) }, { fh: "FoLdEr01", nh: "EpIsOd10", key: "AAAA" }]) assert.throws(() => sw.parseNode(bad), bad === null ? undefined : (e) => e.code === "unsupported");
});

test("folder node: worker restart recovers the node from the page", async () => {
  resetMega();
  const node = { fh: "FoLdEr01", nh: "EpIsOd10", key: b64u(key) };
  globalThis.self = { clients: { matchAll: async () => [{ postMessage: (msg, [port]) => port.postMessage({ node, mime: "video/mp4" }) }] } };
  const res = await sw.handle("s1", req("bytes=0-99999"));
  assert.ok((await readAll(res)).equals(plain.subarray(0, 100_000)));
  delete globalThis.self;
});

after(() => setTimeout(() => process.exit(0), 10));
