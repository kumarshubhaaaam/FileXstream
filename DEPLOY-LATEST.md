# Catalog build 2026-12-07.2

Upload source to your existing repository. On your existing VPS, from the existing Compose project directory:

```bash
cd ~/FileXstream-github
git pull --ff-only origin main
sudo docker compose up -d --build
sudo docker compose ps
```

Keep the existing .env and MongoDB volume. Do not run `docker compose down -v`. The app port is bound to 127.0.0.1:8000 for a local HTTPS reverse proxy. Check the existing proxy before changing its setup.

Reload the admin page. Under Movies & Series, look for Catalog build: 2026-12-07.2, India auto movies, Clear all and Edit source. Metadata import does not grant playback rights. Configure playback only for content and providers you are authorized to use.
