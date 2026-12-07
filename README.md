# File XStream

A Telegram Mini App for streaming video links inside Telegram. Paste a link, press play.

- **Frontend** React + TypeScript + Vite, HLS.js, dash.js, Lucide icons (Inter, bundled locally)
- **Backend** FastAPI, one process that also runs the Aiogram bot
- **Database** MongoDB (Motor)
- **Deploy** Docker, Docker Compose, Koyeb, any VPS

```
backend/app   config · security (initData, admin tokens, rate limit) · ssrf · providers · api · admin · bot · main
frontend/src  Mini App (Home, History, Saved, Profile, Player) and /admin dashboard
```

## What it plays

| Source | How |
|---|---|
| MP4 / WebM | native `<video>`, played directly from the host |
| Mega | `mega.nz` / `mega.io` file links: fetched from Mega and decrypted **in the user's browser**, played in the app's own player |
| SaveFiles | your API key (admin page) -> direct HLS/MP4 in the app's own player |
| HLS `.m3u8` | HLS.js (native on Safari), adaptive + manual quality, subtitles |
| DASH `.mpd` | dash.js, adaptive + manual quality, subtitles |
| YouTube, Vimeo | their official embed players (their own controls) |
| HDPlay4u | movie / series-episode links -> official API (HLS/MP4 in the app's own player) or official embed; off until configured (section 2c) |

Links without a file extension are detected by a headers-only probe (first 1 KB). Video bytes never pass through your server (the optional Mega relay for non-service-worker clients is the one exception).

**Honest limits**
- Playback happens in the user's browser, so the host must allow it (HTTPS, and CORS for HLS/DASH manifests). Hosts that block cross-origin playback will show a clear error; the app does not proxy or work around that by design.
- DRM-protected streams and auth-gated links are not bypassed. They fail with an explanatory message.
- Embedded providers (YouTube/Vimeo) use their own player controls, so quality, speed and subtitles are theirs.

## 1. Create the bot

1. In Telegram, open **@BotFather** → `/newbot`, copy the token into `BOT_TOKEN`.
2. Deploy first (below) so you have an HTTPS URL, then set `PUBLIC_URL`.
3. **Menu button:** configured automatically on every start via `setChatMenuButton` + `MenuButtonWebApp` with the text `Open XStream`. Nothing to do in BotFather.
4. **Main Mini App** (BotFather has no API for this, so it's a one-time manual step): BotFather → `/mybots` → your bot → **Bot Settings → Configure Mini App → Enable Mini App**, set the URL to `PUBLIC_URL`. Optionally `/newapp` to get a direct `t.me/<bot>/<app>` link.
5. `/start` shows the **Launch File XStream** inline button. Sending the bot any link replies with a button that opens the player on that link.

## 2. SaveFiles

1. Open `/admin` → **SaveFiles**, paste your API key, **Save key**, then **Test connection**. The key is stored encrypted in MongoDB (keep `SECRET_KEY` stable) and never sent to the browser.
2. Paste any of your SaveFiles links in the app. The backend asks the SaveFiles API for the file, gets a direct HLS or MP4 URL, and plays it in the app's own player (no SaveFiles player, so no player ads). Video bytes go from SaveFiles straight to the user.

The delivery request path defaults to `SAVEFILES_PLAY_PATH=/file/direct_link?file_code={code}`; confirm it against the SaveFiles API docs. Errors show the reason (key rejected, rate limit, timeout, still encoding, deleted); the admin page shows the last error with the key redacted.

Tests: `cd backend && python -m unittest discover -s tests`.

## 2c. HDPlay4u (movies and series episodes)

HDPlay4u is **opt-in and authorization-based**. There is no built-in endpoint: until you paste the embed and/or API details that HDPlay4u authorized for you, every HDPlay4u link returns a clear *"no authorized API or embed is configured"* error. Nothing is scraped, proxied, or worked around, and DRM or auth-gated streams are not bypassed.

**Supported links** (host must be in `HDPLAY4U_HOSTS`, default `hdplay4u.tv` and `www.hdplay4u.tv`; the IMDb ID `tt0000000` is required):

| Kind | Examples |
|---|---|
| Episode (verified site format) | `https://hdplay4u.tv/series/tt12004706/s-05/ep-01` (any season 0-999 and episode 1-9999, e.g. `s-12/ep-105`) |
| Episode (other forms also parsed) | `.../tv/tt0944947/3/9`, `.../3-9`, `.../3x9`, `.../s03e09`, `.../season-3/episode-9`, `?season=3&episode=9` (`s=`/`e=`) |
| Movie (pattern not verified against the site) | `.../movie/tt0111161`, `.../embed?imdb=tt0111161` |

A series link without season and episode, a missing IMDb ID, or an out-of-range number is rejected with a specific message.

**Why HDPlay4u links used to fail:** the first version only knew `hdplay4u.com`. A `hdplay4u.tv` link was therefore not recognised as HDPlay4u, fell into the generic direct-video probe, received an HTML page, and failed with "not a supported video stream". The host list is now `hdplay4u.tv` and `s-05/ep-01` parsing is covered by tests.

**How playback works (no API needed):** HDPlay4u's own site offers an iframe embed whose `src` is the episode page itself (`https://hdplay4u.tv/series/tt5753856/s-01/ep-06`). File XStream uses exactly that: a pasted HDPlay4u link is parsed (IMDb ID, season, episode) and shown in the existing embed player, in your theme and size. The series embed template is built in (`HDPLAY4U_EMBED_EPISODE`). Movies use `https://hdplay4u.tv/watch/{imdb}` by default; override `HDPLAY4U_EMBED_MOVIE` if the site's movie iframe differs. Before showing the embed the server checks that the page allows framing from your `PUBLIC_URL` (`X-Frame-Options` / CSP `frame-ancestors`); if it does not, you get a clear error instead of a blank player. Limits of any embed: HDPlay4u's own player controls (quality, audio, subtitles, speed) are shown, and watch position is not available.

**Configure** (`.env`, see `.env.example`). Use either or both; placeholders are `{imdb}`, `{season}`, `{episode}`:

- **Embed:** `HDPLAY4U_EMBED_MOVIE`, `HDPLAY4U_EMBED_EPISODE` (https only). The embed host is added to the CSP `frame-src` and Permissions-Policy automatically, and shown in the existing embed player.
- **API:** `HDPLAY4U_API_BASE`, `HDPLAY4U_API_KEY`, `HDPLAY4U_KEY_HEADER` (default `X-API-Key`), `HDPLAY4U_API_MOVIE`, `HDPLAY4U_API_EPISODE`, `HDPLAY4U_PREFER=hls|mp4`. The JSON is expected to carry `hls` / `m3u8` and/or `sources[]` (`url`, `quality`) under the top level or `result`/`data`; adjust the paths to match HDPlay4u's documentation. HLS/MP4 then plays in the app's own player, so quality, audio tracks and subtitles come from the stream's manifest, as for any HLS link. If the API gives a definite "gone" / key-rejected answer it is shown as is; on a transient failure the embed is used as a fallback when configured.
- `HDPLAY4U_EMBED_CHECK=true` probes the embed's first KB: 404/410 = unavailable, and a framing ban (see above) is reported. Other probe failures let the embed try.
- `HDPLAY4U_META=true` reads the title and poster (`og:title`, `og:image`, at most 64 KB) from the pasted page, and a 404 there means the episode does not exist. Metadata only; no stream is extracted.

**Behaviour**
- Admin -> **Providers** has an HDPlay4u toggle (like the others); disabled returns "playback is currently disabled".
- Credits are charged only after a successful resolve, so an unsupported, unavailable, disabled or failed link costs nothing. The embed itself cannot report errors that happen after it loads.
- Watch history and favorites key off the pasted link; an embed records the play only (no position), as with YouTube/Vimeo. Overview shows HDPlay4u sessions and failures per provider.
- SSRF protection, URL validation and rate limits are the same as every other provider; API answers are cached for 90 s. Video bytes never pass through your server.

Tests: `backend/tests/test_hdplay4u_core.py` (link parsing, API parsing) and `test_hdplay4u_flow.py` (gating, errors, embed/API paths).

## 2d. Popular Movies & Series

Movies are **off by default** (Admin -> Movies & Series -> Popular Movies switch turns them on); **Popular Series** contains only administrator-selected titles. The homepage shows **Popular Movies** (when on) and **Popular Series** rails (only manually selected titles, up to 200 per section; "See all" opens the full list with infinite scroll). Tapping a title opens its page: poster, description, genres, runtime, rating, **Watch Now** and **Save**. Series add a season selector and an episode list (thumbnail, number, title, duration, air date, per-episode progress), **Resume / Next** on the main button, and Previous / Next episode inside the player.

**Metadata** comes from TMDB's official API. Set `TMDB_API_KEY` (or `TMDB_ACCESS_TOKEN`) in `.env`; without it the sections stay hidden. IMDb ratings need an optional `OMDB_API_KEY`; without it each card shows the TMDB score and says "TMDB" (a score is never labelled IMDb unless it is). The TMDB attribution line is in Profile, as TMDB's terms require.

**Playback is only enabled through the authorized source** (section 2c). A title is playable when HDPlay4u is switched on in Admin -> Providers and has an embed/API configured for that kind: episodes work with the shipped series embed template, movies use `https://hdplay4u.tv/watch/{imdb}` by default (override with `HDPLAY4U_EMBED_MOVIE`). Otherwise Watch Now is disabled and says why. Episodes that have not aired yet are disabled. Watch buttons use the existing `/api/resolve`, so credits, ads, blocklists and History behave exactly as for a pasted link.

**Progress.** Episode state comes from the existing watch history. Players that report a position (HLS/MP4 from the HDPlay4u API) show a progress bar and "x left". HDPlay4u's embed cannot report a position, so embedded episodes show "Started", and Resume goes to the last episode you opened (or the next one, if it was finished).

**Performance.** Everything is cached in MongoDB (`catalog`, `catalog_titles`, `catalog_seasons`): users never call TMDB. Automatic popularity refresh is disabled; titles and seasons retain their existing metadata cache behavior. Cache rows expire on their own after 60 days. Posters and thumbnails are lazy-loaded at the right TMDB size; the homepage is one small request.

**Admin -> Movies & Series.** Both sections are manual-only. Existing IDs in the stored `order` lists remain selected; legacy automatic results are no longer displayed. Search TMDB by title or IMDb ID and add a title, remove or restore it, reorder with the arrows / Top, and feature up to 6 selected titles. Clear all in either section or in the Manual catalog panel to clear both. Clearing and removing preserve saved playback-source records; re-adding a title restores its saved sources. An empty section stays empty and is hidden on the homepage. No additional environment variables are required. 

**Saved.** Saving a movie or series keeps the title (not a stream) in Saved; opening it from there goes to its page. The homepage no longer shows Saved or Recently Watched: they live in their tabs. Continue Watching stays, with one card per series.

Tests: run each file on its own, e.g. `cd backend && for f in tests/test_*.py; do python -m unittest $f; done` (some older files stub shared modules differently, so `unittest discover` in one process reports five unrelated `test_tads_flow` errors that also occur on the original project).

## 2a. Mega

Paste a `https://mega.nz/file/<id>#<key>` link (also `mega.io`, `mega.co.nz`, legacy `#!id!key`) and it plays in the same player, with the same theme and controls.

How it is fast: Mega files are AES-128-CTR encrypted and the key is in the link, so nothing can be played by a plain `<video src>`. `frontend/public/mega-sw.js` (a service worker) answers the player's Range requests by downloading ciphertext from Mega in parallel (512 KB first chunk for a quick start, then 1 MB chunks, 5 at a time), decrypting with Web Crypto and returning a normal `206` stream. Seeking just starts new parallel downloads. **Your server carries no video bytes.** Mega download URLs are tied to the requester's IP, which is why this runs in the user's browser, and each user also gets their own Mega transfer quota.

Fallback: clients without service workers (notably iOS Telegram) are served by `/api/mega/stream/<token>` on your server, which downloads and decrypts the same way. It uses your server's bandwidth and IP quota; set `MEGA_PROXY=false` to disable it.

Limits: MP4/H.264 + AAC is the reliable case; MKV/AVI/HEVC depend on the user's device codecs. If Mega's transfer limit is hit the app says so. Tests: `cd backend && python -m unittest discover -s tests` and `cd frontend && npm run test:mega`.

### Mega folders (playlist)

Paste a `https://mega.nz/folder/<id>#<key>` link (also `mega.io`, legacy `#F!id!key`, and `.../folder/<sub>` or `.../file/<id>` suffixes) and the app shows a **playlist** of every video and image inside it (sub-folders included, natural sort, up to 400 files), with Mega's own thumbnails, in the app theme.

- **One folder = one credit.** Opening the folder is one `/api/resolve`. Every video or image in it is then opened straight from the playlist with no further resolve, so no further credit, however many files you watch.
- Each file streams exactly like a single Mega file (service worker, parallel ranges, decrypted in the browser). The server only reads the folder listing and decrypts file names/keys with the folder key; the same relay fallback (`MEGA_PROXY`) covers iOS Telegram.
- Videos: Play all, previous/next, auto-play next (follows the *autoplay* preference), resume per file. Images open in a full-screen viewer with swipe / next / previous.
- Thumbnails are fetched lazily (only rows on screen, 4 at a time) and decrypted in the browser; files without a Mega thumbnail show a placeholder.
- Reopening a folder from History costs one credit again (it is a new folder open) and jumps straight to that file.

## 2b. Ads: Monetag + Tads.me (rotation, 5 + 5 per 24 h)

1. `/admin` → **Ads**: enter the **main zone ID** of your Telegram Mini App (Rewarded Interstitial), pick the format, turn ads on.
2. In the same page, under **Monetag postback**, press **Copy URL** and paste it in Monetag → your Mini App → **Postbacks**. `PUBLIC_URL` must be set, since the URL is built from it.
3. How it works: before every ad the app asks `/api/ads/start` for a one-time `ymid` and passes it to the Monetag SDK (`show({ ymid, requestVar: "unlock" })`). Monetag then calls `/api/ads/postback` from its own server with that `ymid`, `event_type` (impression / click), `reward_event_type` (valued / not_valued) and `estimated_price`.
4. The **Results** panel shows both numbers side by side: what the app saw (watched / failed) and what Monetag confirmed (views, paid views, clicks, estimated earnings). The postback can't be faked from the browser, and each `ymid` is counted once, so Monetag retries never double count.
5. The URL contains a secret key. If it leaks, press **New secret** and paste the new URL in Monetag. Unknown `ymid`s and a `telegram_id` that doesn't match the user who started the ad are ignored and counted separately.

Ads are opt-in: the user taps **Watch 1 ad to unlock N videos**; the number N is set in Admin → Ads. After the ad the server adds N free videos to that user (`credits`), and every video played uses one. If the ad fails nothing is unlocked. With **Unlock only after Monetag confirms** on, videos are granted only once the postback reports a paid view.

### Rotation and the daily limit (fixed)

- Ads rotate automatically: **Monetag → Tads → Monetag → Tads …** The *server* picks the network (`POST /api/ads/start`), the app only shows what it is told to.
- One user can watch at most **5 Monetag + 5 Tads ads in any rolling 24 hours** (10 in total). The number is a constant (`NETWORK_DAILY_CAP` in `backend/app/ads_core.py`), not an admin setting. Only ads that were really granted count, so a failed ad does not use up a slot.
- The cap is enforced on the server twice: when an ad is started and again when it is claimed (parallel claims are re-checked and voided if they would pass the cap). When both networks are used up the unlock button is disabled and shows when the next ad opens (e.g. "Daily ad limit reached · next ad in 3h 12m").
- If the picked network has no ad to show (fails within ~6 s), the app automatically tries the other network once. If only one network is switched on, only that one is used (max 5 per 24 h).

### Tads.me setup

1. Sign up at tads.me → **Publisher → Sites**: add your Mini App's domain (the `PUBLIC_URL` host). Ads do not show on a domain that is not linked to the widget.
2. **Publisher → Widgets**: create a **Fullscreen** widget. In *Webhook URL* paste the URL from `/admin` → **Ads → Tads webhook → Copy URL**.
3. `/admin` → **Ads**: turn **Tads on**, enter the **widget ID** (#ID column), keep *Unlock only after Tads' webhook confirms the view* on, save. Use *Test mode (debug)* first (no real ads), then switch it off.
4. How it works: the app loads `https://w.tads.me/widget.js`, calls `window.tads.init({ widgetId, type: "fullscreen", onShowReward, onAdsNotFound })` and `showAd()` when the user taps the unlock button. Tads then calls `/api/ads/tads-postback` (GET or POST) with `{ telegram_id, widget_id }` when the ad was viewed. Tads sends no signature or ymid, so the secret `key` in the URL authenticates it and the server matches the view to that user's newest open Tads attempt (last 10 min). In strict mode free videos are granted only for a matched attempt, so a faked `onShowReward` in the browser unlocks nothing. Each webhook confirms one attempt.
5. If the webhook is not set up yet, switch the confirmation off: Tads then works client-attested (the browser callback is trusted) and is easier to abuse.
6. The **Results** panel shows Tads in-app counts and webhook counts (views / matched / unmatched) next to Monetag's.

## 3. Run

### Docker Compose (VPS)

```bash
cp .env.example .env     # fill SECRET_KEY, BOT_TOKEN, PUBLIC_URL, ADMIN_PASSWORD
docker compose up -d --build
```

Telegram requires HTTPS. Put a reverse proxy in front, e.g. Caddy:

```
xstrem.example.com {
    reverse_proxy localhost:8000
}
```

### Koyeb

1. Create a MongoDB (Atlas free tier works) and copy its connection string into `MONGODB_URI`.
2. Koyeb → **Create Service → GitHub / Docker**, use this repo's `Dockerfile`, port `8000`, HTTP health check `/healthz`.
3. Add the env vars from `.env.example`. Set `PUBLIC_URL` to the Koyeb app URL (`https://<app>.koyeb.app`) and redeploy.
4. Run a single instance (the bot poller and rate limiter are in-process). To scale out, use `BOT_MODE=webhook` and move rate limits to a shared store.

### Local development

```bash
# backend
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
APP_ENV=development SECRET_KEY=dev-dev-dev-dev-dev BOT_TOKEN=... PUBLIC_URL=https://<tunnel> \
  MONGODB_URI=mongodb://localhost:27017 ADMIN_PASSWORD=dev uvicorn app.main:app --reload
# frontend (proxies /api to :8000)
cd frontend && npm install && npm run dev
```

With `APP_ENV=development` you can open `http://localhost:5173/?dev=12345` in a normal browser (the server then trusts `X-Dev-User`). **Never run production with `APP_ENV=development`.**

## Admin dashboard

`https://<PUBLIC_URL>/admin`, signed in with `ADMIN_USERNAME` / `ADMIN_PASSWORD` (login is rate-limited; tokens are HMAC-signed and expire). It covers users and DAU/MAU, sessions, per-provider stats, failed playbacks, user suspension, provider toggles, maintenance mode, announcements, report moderation (block a video or a host) and server health.

## Security notes

- **Auth:** every API call carries Telegram `initData`, verified server-side with HMAC-SHA256 using the bot token (the official algorithm) and a max age. Suspended users are rejected.
- **SSRF:** only http(s) on a port allowlist, no embedded credentials, DNS resolved (with a DNS-over-HTTPS fallback if the server DNS is broken or returns private IPs) and every address must be public, the connection is pinned to the validated IP, and each redirect is re-validated (max 3). Only headers plus the first KB are read.
- **Rate limits:** per-IP sliding windows (stricter on `/resolve` and admin login).
- **Headers:** CSP, `nosniff`, no-referrer, `frame-ancestors` limited to Telegram.
- **Content:** users can report videos; admins can block a video or a whole host. Blocklists apply to every resolve.
- Secrets live only in environment variables on the backend.

## Status of this build

Backend logic is covered by backend/tests (20 tests). The frontend and Docker image were written without network access in the authoring environment, so `npm install`, `tsc`, `vite build` and the live Telegram flow have **not been run**. Expect to run `docker compose up --build` once and fix anything the compiler flags. The first thing worth checking in a real Telegram client is the player (fullscreen, orientation lock, PiP availability vary by client version).

### Direct MKV playback (owned or authorized media)

Direct HTTPS MKV file URLs are recognized as Matroska, not WebM. A native player
can attempt playback, but actual MKV, HEVC and audio decoding depend on the client.
This does not resolve third-party player pages or refresh expired signed URLs.
For broad web compatibility, prepare a local file you own or are authorized to
convert, using FFmpeg installed on your machine:

```sh
python tools/prepare_owned_video.py input.mkv output.mp4
```

Upload the resulting MP4 to your own authorized media host and use its HTTPS
URL. The tool uses the first video and optional first audio track; it does not
preserve multiple audio tracks or subtitles. No new server proxy or runtime
transcoding is enabled.

## Authorized external player embeds

For player pages you operate or have explicit permission to embed, set `EXTERNAL_EMBED_ORIGINS` in `.env` to the approved exact HTTPS origins (for example `https://player.example.com`). Empty disables this new provider. Restart/recreate the app to apply the origin and browser security policy. The admin Providers page can disable External player playback. Paste an official embed URL in the existing home screen. The original query string stays intact; no media is fetched by the backend. Existing direct media and built-in providers remain unchanged. The embedded page uses its own controls and a restricted iframe; popups, top navigation and downloads are not delegated. Playback and fullscreen depend on the provider, WebView, permissions and supported codecs. Cross-origin iframe loading cannot reliably confirm video playback or read playback position. If the provider blocks framing, obtain an official permitted embed URL; this feature does not override frame policies. A resolved embed can consume an existing playback credit even if the external player later fails. Only use trusted origins serving age-appropriate, authorized content.

### Admin-curated catalog sources

Open Admin → Movies & Series. Search by title or IMDb ID (such as `tt` followed by digits) in the appropriate Movie/Series section. The official TMDB find endpoint maps the IMDb ID to TMDB metadata; `TMDB_API_KEY` or `TMDB_ACCESS_TOKEN` must be set. Select Add, then Edit source. Newly added titles are metadata-only until an authorized source is entered.

- Direct stream: publicly reachable HTTPS media URL ending in `.mp4`, `.m4v`, `.webm`, `.mkv`, `.m3u8` or `.mpd` (query strings supported).
- Embedded player: HTTPS player URL from an origin explicitly permitted in `EXTERNAL_EMBED_ORIGINS`, with permission from the content owner and player provider. The provider must allow iframe embedding. No proxy or frame-policy bypass is provided.
- Series: select each season and episode and save its own link. Disabled removes the playback URL for that episode or movie. Once a title is edited, it uses manual sources only; unconfigured episodes are unavailable rather than falling back to an automatic provider. Existing untouched titles retain their original configuration.

Manual source records live in MongoDB `catalog_sources`, not the expiring metadata cache. Reordering and automatic metadata refreshes do not overwrite them. Changing a URL changes its watch-history key; previously stored watch progress is not migrated. Temporary signed URLs still expire and must be replaced. Keep the existing MongoDB volume when upgrading. Only use content you own or have permission to distribute, and keep the catalog suitable for its audience.

## India automatic movie metadata
Open Admin > Movies & Series and turn on **India auto movies**. The first refresh runs immediately, then the scheduler refreshes daily by default. TMDB Discover uses India watch availability, a six-month release window, global TMDB popularity order, and excludes adult entries. This is not a verified India-only viewership chart. Pinned titles take priority; removals stay excluded within the existing curated exclusion limit. Clear All disables automatic mode. Series remain manual. Ratings use TMDB or optional OMDb. New automatic titles have no inferred streaming URL: use Edit source to attach a licensed direct or authorized embed source. Existing EXTERNAL_EMBED_ORIGINS validation remains in effect. No new environment variables.
