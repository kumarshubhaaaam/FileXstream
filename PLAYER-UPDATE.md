# Player and catalog update (.8)

Based on the .7 Upcoming / Partial Metadata release. No environment or database migration.

- Catalog See all: search titles and years, sort by rating, year or title. Search/sort load all pages in the selected catalog section. Does not add external titles.
- Embedded players no longer overwrite an existing resume point on open. Native close flushes current progress.
- Cooperative licensed HTTPS iframe players can opt in to the FileXstream bridge. Existing sandbox and source authorization checks are unchanged.

## Cooperative player protocol

This is a new FileXstream-specific protocol, not an adapter for any third-party extraction site. A licensed player you control must implement the matching message handler. It receives messages with `protocol: "filexstream-player-v1"` and `action: "hello"`, `"play"`, `"pause"`, or `"seek"` (the latter has numeric `time` in seconds). It may acknowledge with `{protocol: "filexstream-player-v1", type: "ready"}` and report actual progress with `{protocol: "filexstream-player-v1", type: "progress", position: 20, duration: 100}`. An `ended` event has the same numeric fields. Validate parent origin and source on the provider side and always send to the specific trusted parent origin. Use real measured progress. No wildcard target origins. FileXstream accepts only the current frame and exact approved HTTPS origin, validates progress and saves at most once per ten seconds during normal playback. Controls appear only after a ready message. Nonparticipating players still use their own controls, without automatic progress sync.

## Verification

Run `node --experimental-strip-types --test frontend/tests/*.test.mjs` on Node 22. Run `npm install` and `npm run build` inside frontend for a full production build, then deploy normally. No live playback or provider integration was verified here.
