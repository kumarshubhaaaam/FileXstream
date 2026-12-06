# File XStrem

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
| HLS `.m3u8` | HLS.js (native on Safari), adaptive + manual quality, subtitles |
| DASH `.mpd` | dash.js, adaptive + manual quality, subtitles |
| SaveFiles | official API via backend (see below) |
| YouTube, Vimeo | their official embed players (their own controls) |

Links without a file extension are detected by a headers-only probe (first 1 KB). Video bytes never pass through your server.

**Honest limits**
- Playback happens in the user's browser, so the host must allow it (HTTPS, and CORS for HLS/DASH manifests). Hosts that block cross-origin playback will show a clear error; the app does not proxy or work around that by design.
- DRM-protected streams and auth-gated links are not bypassed. They fail with an explanatory message.
- Embedded providers (YouTube/Vimeo) use their own player controls, so quality, speed and subtitles are theirs.

## 1. Create the bot

1. In Telegram, open **@BotFather** → `/newbot`, copy the token into `BOT_TOKEN`.
2. Deploy first (below) so you have an HTTPS URL, then set `PUBLIC_URL`.
3. **Menu button:** configured automatically on every start via `setChatMenuButton` + `MenuButtonWebApp` with the text `Open XStrem`. Nothing to do in BotFather.
4. **Main Mini App** (BotFather has no API for this, so it's a one-time manual step): BotFather → `/mybots` → your bot → **Bot Settings → Configure Mini App → Enable Mini App**, set the URL to `PUBLIC_URL`. Optionally `/newapp` to get a direct `t.me/<bot>/<app>` link.
5. `/start` shows the **Launch File XStrem** inline button. Sending the bot any link replies with a button that opens the player on that link.

## 2. SaveFiles

Uses SaveFiles' official API (`https://savefiles.com/api`, key sent as the `key` query parameter). The key stays on the backend: it is stored **encrypted** in MongoDB (Fernet, derived from `SECRET_KEY`), shown only masked, and never sent to the browser. Keep `SECRET_KEY` stable; if it changes, re-enter the key.

**Configure from the browser:** `/admin` → **SaveFiles**. Enable/disable, paste the key, save, **Test connection** (calls `GET /account/info` and checks the HTTP and JSON status). Settings persist in MongoDB, so they survive container restarts. Environment variables (`.env.example`) are only defaults.

**How playback works**

1. In the admin SaveFiles page, **Add video** with a link or file code. The backend calls `GET /file/info?file_code=...` and parses `result[]` (`file_title`, `file_length`, `player_img`, `canplay`, `file_public`, `file_premium_only`, `file_adult`), normalising numbers/strings.
2. The video is **pending** until an admin presses **Approve** (eligibility is re-checked at that moment). Adult, private, premium-only, not-yet-playable and unverifiable videos are rejected.
3. When a user opens an approved link, the backend re-checks the provider's flags (every playback), then makes a separate delivery request and parses `result.versions[]` (`url`, `name`, `size`) and `result.hls_direct`. HLS is used when present (HLS.js), otherwise the best MP4 (native player). The stream URL is validated by the SSRF guard before it is returned.
4. Anything not approved, adult or unverified is refused. Provider restrictions are never bypassed.

Moderation controls (admin): public-only, block premium-only, max duration, blocked title words. Approval and the adult/unverified rejection are always on.

**Playback modes** (admin → SaveFiles, or `SAVEFILES_MODE`): `auto` (default) tries the API player and falls back to the embed player (`SAVEFILES_EMBED_TEMPLATE`, default `https://streamhls.to/e/{code}`) when SaveFiles is unreachable, rate-limited, blocked or the key fails; `api` never uses the embed; `embed` needs no API key. The embed host must be listed in `SAVEFILES_EMBED_HOSTS` (it is added to the CSP). Admin approval is required in every mode. The fallback is used only for provider/network problems, never when a video is adult, private, deleted or still encoding. Videos added while the API cannot verify them are marked **unverified**: the embed player cannot be content-checked, so review them yourself before approving.

**Approval switches** (admin → SaveFiles → Content moderation): *Require admin approval* (default on) and *Allow videos the API could not verify* (default off). With approval off, any SaveFiles link plays, but the API still rejects adult, private and premium-only videos. If the API is down or you use embed-only mode, those checks are impossible, so such videos play only when *Allow unverified* is on. Videos you rejected stay blocked.

**Errors handled:** invalid key, invalid code, deleted/expired, encoding in progress, playback unavailable, rate limits (429), timeouts, malformed JSON, private/restricted, adult/prohibited, SSRF-blocked addresses. The admin page shows the last successful request and an error log; keys and tokens are redacted from logs (auto-expire after 30 days).

**Verify one thing:** the delivery request path defaults to `SAVEFILES_PLAY_PATH=/file/direct_link?file_code={code}`. I could not open `savefiles.com/api.html` while building this, so confirm that path (and the `result.versions` / `hls_direct` shape) against the docs and change it in the admin page if it differs.

Tests: `cd backend && python -m unittest discover -s tests` (parsing, eligibility, redaction, approval flow, error mapping, encryption; network and MongoDB are faked).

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

`https://<PUBLIC_URL>/admin`, signed in with `ADMIN_USERNAME` / `ADMIN_PASSWORD` (login is rate-limited; tokens are HMAC-signed and expire). It covers users and DAU/MAU, sessions, per-provider stats, failed playbacks, user suspension, provider toggles, maintenance mode, announcements, report moderation (block a video or a host), the SaveFiles integration page and server health.

## Security notes

- **Auth:** every API call carries Telegram `initData`, verified server-side with HMAC-SHA256 using the bot token (the official algorithm) and a max age. Suspended users are rejected.
- **SSRF:** only http(s) on a port allowlist, no embedded credentials, DNS resolved and every address must be public, the connection is pinned to the validated IP, and each redirect is re-validated (max 3). Only headers plus the first KB are read.
- **Rate limits:** per-IP sliding windows (stricter on `/resolve` and admin login).
- **Headers:** CSP, `nosniff`, no-referrer, `frame-ancestors` limited to Telegram.
- **Content:** users can report videos; admins can block a video or a whole host. Blocklists apply to every resolve.
- Secrets live only in environment variables on the backend.

## Status of this build

Backend logic is covered by `backend/tests` (34 tests, passing). The offline authoring environment had no `npm`/`pip` network access, so `npm run build`, the Docker image and the live Telegram + real SaveFiles flow have **not** been run. Run `docker compose up --build`, open `/admin` → SaveFiles, test the connection, add an authorized, age-appropriate sample video and approve it.
