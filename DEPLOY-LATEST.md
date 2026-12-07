# Catalog build 2026-12-07.3

Upload source to your existing repository. On your existing VPS, from the existing Compose project directory:

```bash
cd ~/FileXstream-github
git pull --ff-only origin main
sudo docker compose up -d --build
sudo docker compose ps
```

Keep the existing .env and MongoDB volume. Do not run `docker compose down -v`. The app port is bound to 127.0.0.1:8000 for a local HTTPS reverse proxy. Check the existing proxy before changing its setup.

Reload the admin page. Under Movies & Series, look for Catalog build: 2026-12-07.3, India auto movies, Clear all and Edit source. Metadata import does not grant playback rights. Configure playback only for content and providers you are authorized to use.

## Bulk licensed movie sources

Export the exact TMDB-ID-to-playback-URL mapping from your authorized provider or owned media catalog. Set it as one JSON object in `.env`, e.g. `LICENSED_MOVIE_SOURCES_JSON='{"101":{"mode":"stream","url":"https://media.example.com/owned.mp4"}}'`. Embed entries use mode `embed` and an approved origin in `EXTERNAL_EMBED_ORIGINS`. IDs without a valid match are not enabled by this feature. An explicit manual edit or disabled source takes precedence. Recreate the app after changing the environment. No guessed URLs or third-party catalog scraping. No additional streaming proxy.

## Catalog build 2026-12-07.4: admin JSON import

After deploying the updated image, open Admin → Movies & Series → Movie Sources · JSON Import. Paste a JSON object (not a shell assignment), for example:

```json
{"10378":{"mode":"stream","url":"https://media.example.com/your-licensed-film.mp4"}}
```

Use your own licensed URLs; approved HTTPS embed origins still follow the existing configuration. Maximum 100 entries per import. Confirm streaming rights. Existing explicit sources (even disabled entries) are skipped unless overwrite is checked. Import saves sources, not homepage selections; matching existing or future catalog titles will use them. Existing environment-based fallback stays in place. No new environment variable or restart is needed for future imports. URL checks do not confirm actual playback availability or licensing. Database writes are per entry; a database failure mid-import can leave earlier validated entries saved.
