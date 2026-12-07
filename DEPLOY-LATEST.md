# File XStream deployment

Upload source to your existing repository. On your existing VPS, from the existing Compose project directory:

```bash
cd ~/FileXstream-github
git pull --ff-only origin main
sudo docker compose up -d --build
sudo docker compose ps
```

Keep the existing .env and MongoDB volume. Do not run `docker compose down -v`. The app port is bound to 127.0.0.1:8000 for a local HTTPS reverse proxy. Check the existing proxy before changing its setup.

Reload the admin page. Under Movies & Series, look for Catalog build: 2026-12-07.7, JSON-only movie catalog, Movie Sources · JSON Import, Clear all and Edit source. Metadata import does not grant playback rights. Configure playback only for content and providers you are authorized to use.

## Bulk licensed movie sources

Export the exact TMDB-ID-to-playback-URL mapping from your authorized provider or owned media catalog. Set it as one JSON object in `.env`, e.g. `LICENSED_MOVIE_SOURCES_JSON='{"101":{"mode":"stream","url":"https://media.example.com/owned.mp4"}}'`. Embed entries use mode `embed` and an approved origin in `EXTERNAL_EMBED_ORIGINS`. IDs without a valid match are not enabled by this feature. An explicit manual edit or disabled source takes precedence. Recreate the app after changing the environment. No guessed URLs or third-party catalog scraping. No additional streaming proxy.

## Catalog build 2026-12-07.4: admin JSON import

After deploying the updated image, open Admin → Movies & Series → Movie Sources · JSON Import. Paste a JSON object (not a shell assignment), for example:

```json
{"10378":{"mode":"stream","url":"https://media.example.com/your-licensed-film.mp4"}}
```

Use your own licensed URLs; approved HTTPS embed origins still follow the existing configuration. Maximum 100 entries per import. Confirm streaming rights. Existing explicit sources (even disabled entries) are skipped unless overwrite is checked. Import saves sources, not homepage selections; matching existing or future catalog titles will use them. Existing environment-based fallback stays in place. No new environment variable or restart is needed for future imports. URL checks do not confirm actual playback availability or licensing. Database writes are per entry; a database failure mid-import can leave earlier validated entries saved.

## Catalog build 2026-12-07.5: JSON-only movies and cast

Popular Movies and movie entries in Featured are now limited to movies selected through a successful admin JSON import. The automatic popularity mode is removed from the admin and cannot be enabled through the settings API. Series remain manually curated. Saved items and watch history are not modified.

Existing databases do not record whether old sources were saved through JSON or through an individual editor. Therefore this version starts with an empty movie selection registry, while preserving all source records and user data. Re-import your authorized JSON once to select those movies. Identical previously stored sources are re-selected without checking overwrite; changed or disabled sources require explicit overwrite. New valid imports append to the current selection; use Clear all within Popular Movies to start over (the underlying source records are retained). Removal never fills a slot with another movie. Imports validate all URLs and movie metadata before source writes. Movie metadata and cast credits come from TMDB, with up to 15 cast members, character names and available profile images. Old cached title details are refreshed once when opened to include credits.

No new environment variables. Continue using the existing TMDB key and approved player settings. Playback URL validation and rights confirmation remain unchanged. No new video processing, provider scraping or URL generation.

## Upcoming movies and iOS playback

- Only successful JSON imports appear in movie catalog sections. Movies with a future TMDB primary release date or an explicitly pre-release production status are listed under Upcoming Movies, including a separate See all list. They cannot be played from the title page until the release metadata allows it. Dates are TMDB metadata, not a guarantee of Indian OTT availability.
- The blanket iOS playback block has been removed. Playback still depends on WebView and media-codec compatibility; no transcoding or provider security changes were added.
- External player headings are simplified. Source details remain accessible below the player, and any embedded site's own UI is unchanged.
- The series-only search placeholder TS2367 build error is corrected.
- Existing catalog database and environment settings need no migration or new variable.

## Catalog build 2026-12-07.7: release metadata and partial imports

Existing JSON-selected movies refresh automatically using TMDB release dates and status, prioritizing Indian public release dates (excluding premieres). Stale pre-update records are refreshed on catalog load; subsequent refreshes use a 24-hour detail cache. The background scheduler checks selected movies periodically. Unknown release dates without a released status appear as Date pending rather than being presented as released. Release dates are metadata, not streaming rights or OTT availability.

A valid TMDB movie response can now be imported without a poster, rating, overview or date. No invented metadata is used; missing images show a placeholder. A completely unavailable/invalid TMDB ID is reported individually and does not cancel the other valid imports. Invalid URL/rights/JSON validation still rejects the batch before source writes. Existing playback restrictions remain unchanged. No new environment variables or database deletion.
