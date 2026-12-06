/* File XStream: Mega streaming service worker.
 *
 * Mega files are AES-128-CTR encrypted and the key is part of the link. The <video> element asks this worker for
 * /__mega/<sid>.mp4 with Range headers; the worker pulls ciphertext ranges straight from Mega's storage servers
 * (several in parallel), decrypts them with Web Crypto and answers with a normal 206 stream. Nothing goes through
 * your server, and seeking is instant because every Range request becomes its own parallel download.
 */
(function (root) {
  "use strict";

  var API = "https://g.api.mega.co.nz/cs";
  var FIRST_CHUNK = 512 * 1024;     // small first request: playback starts quickly
  var CHUNK = 1024 * 1024;          // then 1 MiB per request
  var CONCURRENCY = 5;              // parallel downloads per stream (Mega throttles single connections)
  var RETRIES = 4;
  var URL_TTL = 20 * 60 * 1000;     // ask Mega for a fresh download URL every 20 minutes
  var PREFIX = "/__mega/";

  var sessions = new Map();         // sid -> state

  function MegaError(message, code, status) {
    var e = new Error(message);
    e.code = code || "unreachable";
    e.status = status || 502;
    return e;
  }

  var API_ERRORS = {
    "-9": ["This Mega link doesn't exist or was removed", "expired"],
    "-8": ["This Mega link has expired", "expired"],
    "-16": ["This Mega link was taken down by Mega", "forbidden"],
    "-11": ["This Mega file is private", "forbidden"],
    "-14": ["The key in this Mega link is wrong or incomplete", "unsupported"],
    "-17": ["Mega's download limit was reached for now. Try again in a few hours", "quota"],
    "-3": ["Mega is busy right now, try again in a moment", "unreachable"],
    "-4": ["Mega is busy right now, try again in a moment", "unreachable"],
    "-18": ["Mega is temporarily unavailable, try again shortly", "unreachable"]
  };

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function b64d(s) {
    s = String(s).replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    var bin = atob(s), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  // https://mega.nz/file/<id>#<key>   or   https://mega.nz/#!<id>!<key>   (mega.nz / mega.io / mega.co.nz)
  var LINK_RE = /^https?:\/\/(?:www\.)?mega\.(?:nz|io|co\.nz)\/(?:file\/([\w-]{8})#|#!([\w-]{8})!)([\w-]{43})(?![\w-])/i;

  function parseLink(link) {
    var m = LINK_RE.exec(String(link || "").trim());
    if (!m) throw MegaError("This Mega link is incomplete. It must include the key after the # sign", "unsupported", 422);
    var key = b64d(m[3]);
    if (key.length !== 32) throw MegaError("This Mega link's key looks invalid", "unsupported", 422);
    var aes = new Uint8Array(16);
    for (var i = 0; i < 16; i++) aes[i] = key[i] ^ key[i + 16];
    return { id: m[1] || m[2], aesKey: aes, nonce: key.slice(16, 24) };
  }

  // A file inside a Mega *folder* link: the page hands over the folder handle, the node handle and the node's own
  // 32-byte key (the server already decrypted it with the folder key). It then streams exactly like a file link.
  function parseNode(node) {
    var fh = node && node.fh, nh = node && node.nh, key;
    if (!/^[\w-]{8}$/.test(String(fh || "")) || !/^[\w-]{8}$/.test(String(nh || ""))) throw MegaError("This Mega file reference is invalid", "unsupported", 422);
    try { key = b64d(node.key); } catch (e) { key = null; }
    if (!key || key.length !== 32) throw MegaError("This Mega file's key looks invalid", "unsupported", 422);
    var aes = new Uint8Array(16);
    for (var i = 0; i < 16; i++) aes[i] = key[i] ^ key[i + 16];
    return { id: nh, folder: fh, aesKey: aes, nonce: key.slice(16, 24) };
  }

  function parseRange(header, size) {
    // null = no Range header (whole file); "bad" = unsatisfiable; otherwise [start, end] inclusive
    if (!header || header.indexOf("bytes=") !== 0 || header.indexOf(",") >= 0) return null;
    var parts = header.slice(6).trim().split("-");
    if (parts.length !== 2) return "bad";
    var a = parts[0], b = parts[1], start, end;
    if (a === "") {
      var n = parseInt(b, 10);
      if (!(n > 0)) return "bad";
      start = Math.max(0, size - n); end = size - 1;
    } else {
      start = parseInt(a, 10);
      end = b === "" ? size - 1 : parseInt(b, 10);
    }
    if (isNaN(start) || isNaN(end)) return "bad";
    end = Math.min(end, size - 1);
    if (start < 0 || start > end || start >= size) return "bad";
    return [start, end];
  }

  // ---- Mega API ----
  async function apiCall(cmd, folder) {
    var last = null;
    for (var attempt = 0; attempt < 4; attempt++) {
      try {
        // no custom Content-Type -> text/plain -> "simple" CORS request, no preflight
        var qs = "?id=" + Math.floor(Math.random() * 1e9) + (folder ? "&n=" + encodeURIComponent(folder) : "");
        var r = await fetch(API + qs, { method: "POST", body: JSON.stringify([cmd]), credentials: "omit" });
        if (r.status >= 500) throw MegaError("Mega is temporarily unavailable, try again shortly", "unreachable");
        var data = await r.json();
        var item = Array.isArray(data) ? data[0] : data;
        if (typeof item !== "number") return item;
        var info = API_ERRORS[String(item)] || ["Mega returned error " + item, "unreachable"];
        last = MegaError(info[0], info[1], info[1] === "quota" ? 509 : 502);
        if (item !== -3 && item !== -4 && item !== -18) throw last;
      } catch (e) {
        if (e && e.code && e.code !== "unreachable") throw e;
        last = e && e.code ? e : MegaError("Mega could not be reached", "unreachable");
      }
      await sleep(400 * Math.pow(2, attempt));
    }
    throw last || MegaError("Mega could not be reached", "unreachable");
  }

  function makeState(sid, link, mime, node) {
    var p = node ? parseNode(node) : parseLink(link);
    var st = {
      sid: sid, link: link, node: node || null, folder: p.folder || "", mime: mime || "video/mp4", id: p.id, nonce: p.nonce, aesKey: p.aesKey,
      cryptoKey: null, url: null, urlAt: 0, size: 0, endAdj: 0, pending: null
    };
    sessions.set(sid, st);
    if (sessions.size > 12) sessions.delete(sessions.keys().next().value); // keep only recent streams
    return st;
  }

  async function ensureUrl(st, force) {
    if (!st.cryptoKey) {
      st.cryptoKey = await crypto.subtle.importKey("raw", st.aesKey, "AES-CTR", false, ["decrypt"]);
    }
    if (!force && st.url && Date.now() - st.urlAt < URL_TTL) return;
    if (!st.pending) {
      st.pending = (async function () {
        var j = st.folder
          ? await apiCall({ a: "g", g: 1, ssl: 1, n: st.id }, st.folder)
          : await apiCall({ a: "g", g: 1, ssl: 1, p: st.id });
        if (!j || typeof j.g !== "string" || !j.g) throw MegaError("Mega did not return a download address", "unreachable");
        var u = j.g.replace(/^http:\/\//, "https://").replace(/\/+$/, "");
        if (!/^https:\/\/[\w.-]+\.mega(?:\.co)?\.nz\//.test(u + "/")) throw MegaError("Mega returned an unexpected download address", "unreachable");
        st.url = u; st.size = Number(j.s) || 0; st.urlAt = Date.now();
      })().finally(function () { st.pending = null; });
    }
    await st.pending;
  }

  // AES-CTR counter block = 8-byte nonce + 8-byte big-endian block index (offset / 16). Offset must be 16-aligned.
  async function decrypt(st, offset, buf) {
    var counter = new Uint8Array(16);
    counter.set(st.nonce, 0);
    var blk = Math.floor(offset / 16), dv = new DataView(counter.buffer);
    dv.setUint32(8, Math.floor(blk / 4294967296));
    dv.setUint32(12, blk >>> 0);
    var out = await crypto.subtle.decrypt({ name: "AES-CTR", counter: counter, length: 64 }, st.cryptoKey, buf);
    return new Uint8Array(out);
  }

  // Download + decrypt bytes [s, e] (inclusive) of the file.
  async function fetchChunk(st, s, e, signal) {
    var want = e - s + 1, last = null;
    for (var attempt = 0; attempt <= RETRIES; attempt++) {
      if (signal.aborted) throw MegaError("aborted", "aborted", 499);
      try {
        await ensureUrl(st, false);
        var r = await fetch(st.url + "/" + s + "-" + (e + st.endAdj), { signal: signal, credentials: "omit", cache: "no-store" });
        if (r.status === 403 || r.status === 404 || r.status === 410) { st.url = null; throw MegaError("The Mega download link expired", "expired"); }
        if (r.status === 509) throw MegaError(API_ERRORS["-17"][0], "quota", 509);
        if (!r.ok) throw MegaError("Mega responded with an error (" + r.status + ")", "unreachable");
        var buf = await r.arrayBuffer();
        if (buf.byteLength === want - 1 && st.endAdj === 0 && want > 1) { st.endAdj = 1; attempt--; continue; } // end was exclusive
        if (buf.byteLength < want) throw MegaError("Mega returned a short read", "unreachable");
        if (buf.byteLength > want) buf = buf.slice(0, want);
        return await decrypt(st, s, buf);
      } catch (err) {
        if (signal.aborted) throw err;
        if (err && (err.code === "quota" || err.code === "forbidden")) throw err;
        last = err && err.code ? err : MegaError("Mega could not be reached", "unreachable");
        await sleep(250 * Math.pow(2, attempt));
      }
    }
    throw last;
  }

  // Ordered stream of decrypted bytes [start, end]; up to CONCURRENCY chunks download in parallel.
  function makeStream(st, start, end) {
    var ac = new AbortController();
    var off = start - (start % 16), skip = start - off, isFirst = true, inflight = [];
    function launch() {
      while (inflight.length < CONCURRENCY && off <= end) {
        var n = isFirst ? FIRST_CHUNK : CHUNK;
        isFirst = false;
        var e = Math.min(off + n - 1, end);
        var p = fetchChunk(st, off, e, ac.signal);
        p.catch(function () { /* surfaced through pull(); avoids unhandled rejection after cancel */ });
        inflight.push(p);
        off = e + 1;
      }
    }
    return new ReadableStream({
      pull: async function (controller) {
        launch();
        if (!inflight.length) { controller.close(); return; }
        var data = await inflight.shift();
        launch();
        if (skip) { data = data.subarray(skip); skip = 0; }
        controller.enqueue(data);
        if (!inflight.length && off > end) controller.close();
      },
      cancel: function () { ac.abort(); }
    }, { highWaterMark: 1 });
  }

  async function askPage(sid) {
    // after the worker was restarted by the browser it forgot the stream: ask the page which link belongs to sid
    var list = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (var i = 0; i < list.length; i++) {
      var reply = await new Promise(function (resolve) {
        var ch = new MessageChannel();
        ch.port1.onmessage = function (ev) { resolve(ev.data); };
        setTimeout(function () { resolve(null); }, 1500);
        list[i].postMessage({ type: "mega-need", sid: sid }, [ch.port2]);
      });
      if (reply && (reply.link || reply.node)) return reply;
    }
    return null;
  }

  async function getState(sid) {
    var st = sessions.get(sid);
    if (st) return st;
    var info = await askPage(sid);
    if (!info) throw MegaError("This stream expired. Close the video and open it again", "expired", 410);
    return makeState(sid, info.link, info.mime, info.node);
  }

  async function handle(sid, request) {
    var st = await getState(sid);
    await ensureUrl(st, false);
    var size = st.size;
    if (!(size > 0)) throw MegaError("Mega reported an empty file", "unsupported", 404);
    var range = parseRange(request.headers.get("range"), size);
    if (range === "bad") return new Response(null, { status: 416, headers: { "Content-Range": "bytes */" + size } });
    var start = range ? range[0] : 0, end = range ? range[1] : size - 1;
    var headers = {
      "Accept-Ranges": "bytes", "Content-Type": st.mime, "Content-Length": String(end - start + 1),
      "Cache-Control": "no-store"
    };
    if (range) headers["Content-Range"] = "bytes " + start + "-" + end + "/" + size;
    var status = range ? 206 : 200;
    if (request.method === "HEAD") return new Response(null, { status: status, headers: headers });
    return new Response(makeStream(st, start, end), { status: status, headers: headers });
  }

  async function open(d) {
    try {
      var st = makeState(d.sid, d.link, d.mime, d.node);
      await ensureUrl(st, true);
      return { ok: true, size: st.size };
    } catch (err) {
      sessions.delete(d.sid);
      return { ok: false, code: err.code || "unreachable", message: err.message || "Mega could not be reached" };
    }
  }

  if (typeof self !== "undefined" && typeof self.addEventListener === "function" && typeof ServiceWorkerGlobalScope !== "undefined") {
    self.addEventListener("install", function () { self.skipWaiting(); });
    self.addEventListener("activate", function (e) { e.waitUntil(self.clients.claim()); });
    self.addEventListener("message", function (e) {
      var d = e.data || {};
      if (d.type === "mega-open" && e.ports && e.ports[0]) {
        var port = e.ports[0];
        e.waitUntil(open(d).then(function (r) { port.postMessage(r); }));
      } else if (d.type === "mega-close") sessions.delete(d.sid);
    });
    self.addEventListener("fetch", function (e) {
      var u = new URL(e.request.url);
      if (u.origin !== self.location.origin || u.pathname.indexOf(PREFIX) !== 0) return;
      var sid = u.pathname.slice(PREFIX.length).split(".")[0];
      e.respondWith(handle(sid, e.request).catch(function (err) {
        return new Response(String((err && err.message) || err), { status: (err && err.status) || 502, headers: { "Content-Type": "text/plain" } });
      }));
    });
  }

  root.__megaSW = { parseLink: parseLink, parseNode: parseNode, parseRange: parseRange, makeState: makeState, handle: handle, open: open, sessions: sessions, decrypt: decrypt, makeStream: makeStream, ensureUrl: ensureUrl };
  if (typeof module !== "undefined" && module.exports) module.exports = root.__megaSW;
})(typeof self !== "undefined" ? self : globalThis);
