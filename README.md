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

I could not find public SaveFiles API documentation, so the endpoint is **not hard-coded**. Take the details from SaveFiles' official API docs / your account and set:

```
SAVEFILES_API_BASE=https://<official api host>
SAVEFILES_INFO_PATH=/<path>?file_code={code}      # {code} comes from the pasted link
SAVEFILES_API_KEY=<your key>
SAVEFILES_AUTH_MODE=query|bearer|header
SAVEFILES_KEY_PARAM=key                           # query param or header name
SAVEFILES_FIELD_STREAM=...                        # JSON field(s) holding the playable URL
```

The key stays on the server; users only receive the resulting playback URL. Until these are set, SaveFiles links are recognised but report "not configured" (the admin Health page shows the status). Expired/unavailable (404/410) and restricted (401/403) links get specific messages.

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
- **SSRF:** only http(s) on a port allowlist, no embedded credentials, DNS resolved and every address must be public, the connection is pinned to the validated IP, and each redirect is re-validated (max 3). Only headers plus the first KB are read.
- **Rate limits:** per-IP sliding windows (stricter on `/resolve` and admin login).
- **Headers:** CSP, `nosniff`, no-referrer, `frame-ancestors` limited to Telegram.
- **Content:** users can report videos; admins can block a video or a whole host. Blocklists apply to every resolve.
- Secrets live only in environment variables on the backend.

## Status of this build

The Python backend passes a syntax check. The frontend and Docker image were written without network access in the authoring environment, so `npm install`, `tsc`, `vite build` and the live Telegram flow have **not been run**. Expect to run `docker compose up --build` once and fix anything the compiler flags. The first thing worth checking in a real Telegram client is the player (fullscreen, orientation lock, PiP availability vary by client version).
