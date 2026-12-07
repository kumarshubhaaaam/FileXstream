"""Environment-driven configuration. Secrets are only ever read server-side."""
import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _clean(value: str) -> str:
    return value.strip().strip("\"'").strip()


def _api_base(raw: str, default: str = "https://savefiles.com/api") -> str:
    """Empty -> default; missing scheme -> https://; surrounding quotes/spaces/trailing slash removed."""
    v = _clean(raw)
    if not v:
        v = default
    if "://" not in v:
        v = "https://" + v.lstrip("/")
    return v.rstrip("/")


def _list(name: str) -> list[str]:
    return [x.strip() for x in os.getenv(name, "").split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    # Core
    env: str = os.getenv("APP_ENV", "production")
    secret_key: str = os.getenv("SECRET_KEY", "")
    public_url: str = os.getenv("PUBLIC_URL", "").rstrip("/")
    mongo_uri: str = os.getenv("MONGODB_URI", "mongodb://mongo:27017")
    mongo_db: str = os.getenv("MONGODB_DB", "filexstrem")

    # Telegram
    bot_token: str = os.getenv("BOT_TOKEN", "")
    bot_mode: str = os.getenv("BOT_MODE", "polling")  # polling | webhook | off
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")
    menu_button_text: str = os.getenv("MENU_BUTTON_TEXT", "Open XStream")
    init_data_max_age: int = _int("INIT_DATA_MAX_AGE", 86400)

    # Admin
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "")
    admin_token_ttl: int = _int("ADMIN_TOKEN_TTL", 8 * 3600)

    # SaveFiles (official API). The key is normally pasted in /admin; env is only a fallback.
    savefiles_hosts: list[str] = field(default_factory=lambda: _list("SAVEFILES_HOSTS") or ["savefiles.com", "www.savefiles.com"])
    savefiles_api_base: str = _api_base(os.getenv("SAVEFILES_API_BASE", ""))
    savefiles_api_key: str = os.getenv("SAVEFILES_API_KEY", "")
    savefiles_key_param: str = (_clean(os.getenv("SAVEFILES_KEY_PARAM", "")) or "key")
    savefiles_account_path: str = (_clean(os.getenv("SAVEFILES_ACCOUNT_PATH", "")) or "/account/info")
    savefiles_info_path: str = (_clean(os.getenv("SAVEFILES_INFO_PATH", "")) or "/file/info?file_code={code}")
    # Delivery request (returns result.versions[] / result.hls_direct). Confirm the exact path in api.html.
    savefiles_play_path: str = (_clean(os.getenv("SAVEFILES_PLAY_PATH", "")) or "/file/direct_link?file_code={code}")
    # hls (adaptive, default) | mp4 (direct file, often smoother if the HLS segments are slow)
    savefiles_prefer: str = ("mp4" if _clean(os.getenv("SAVEFILES_PREFER", "")).lower() == "mp4" else "hls")
    savefiles_field_title: str = os.getenv("SAVEFILES_FIELD_TITLE", "file_title")
    savefiles_field_thumb: str = os.getenv("SAVEFILES_FIELD_THUMB", "player_img")
    savefiles_field_duration: str = os.getenv("SAVEFILES_FIELD_DURATION", "file_length")

    # HDPlay4u. Disabled until the operator pastes the official embed template and/or API details provided by
    # HDPlay4u under their authorization. Placeholders: {imdb} {season} {episode}. Nothing is guessed or bypassed.
    hdplay4u_hosts: list[str] = field(default_factory=lambda: _list("HDPLAY4U_HOSTS") or ["hdplay4u.tv", "www.hdplay4u.tv"])
    hdplay4u_embed_movie: str = _clean(os.getenv("HDPLAY4U_EMBED_MOVIE", "")) or "https://hdplay4u.tv/watch/{imdb}"  # movie page, same pattern as the episode embed
    hdplay4u_embed_episode: str = _clean(os.getenv("HDPLAY4U_EMBED_EPISODE", "")) or "https://hdplay4u.tv/series/{imdb}/s-{season2}/ep-{episode2}"  # the iframe src HDPlay4u itself gives for embedding
    hdplay4u_meta: bool = _bool("HDPLAY4U_META", True)  # read og:title/og:image (<=64 KB) from the pasted page; 404 = unavailable
    hdplay4u_embed_check: bool = _bool("HDPLAY4U_EMBED_CHECK", True)  # 1 KB probe: a 404/410 embed = unavailable, no credit
    hdplay4u_api_base: str = _clean(os.getenv("HDPLAY4U_API_BASE", "")).rstrip("/")
    hdplay4u_api_key: str = os.getenv("HDPLAY4U_API_KEY", "").strip()
    hdplay4u_key_header: str = _clean(os.getenv("HDPLAY4U_KEY_HEADER", "")) or "X-API-Key"
    hdplay4u_api_movie: str = _clean(os.getenv("HDPLAY4U_API_MOVIE", "")) or "/movie/{imdb}"
    hdplay4u_api_episode: str = _clean(os.getenv("HDPLAY4U_API_EPISODE", "")) or "/tv/{imdb}/{season}/{episode}"
    hdplay4u_prefer: str = "mp4" if _clean(os.getenv("HDPLAY4U_PREFER", "")).lower() == "mp4" else "hls"

    # Discover (Popular Movies & Series). Metadata comes from TMDB's official API (free key, https://www.themoviedb.org/settings/api).
    # Use either a v3 API key or a v4 read access token. IMDb ratings come from the OMDb API (optional key); without it the
    # card shows the TMDB score and labels it as such, never as IMDb.
    tmdb_api_key: str = _clean(os.getenv("TMDB_API_KEY", ""))
    tmdb_access_token: str = _clean(os.getenv("TMDB_ACCESS_TOKEN", ""))
    tmdb_api_base: str = (_clean(os.getenv("TMDB_API_BASE", "")) or "https://api.themoviedb.org/3").rstrip("/")
    tmdb_image_base: str = (_clean(os.getenv("TMDB_IMAGE_BASE", "")) or "https://image.tmdb.org/t/p").rstrip("/")
    tmdb_language: str = _clean(os.getenv("TMDB_LANGUAGE", "")) or "en-US"
    omdb_api_key: str = _clean(os.getenv("OMDB_API_KEY", ""))
    omdb_api_base: str = (_clean(os.getenv("OMDB_API_BASE", "")) or "https://www.omdbapi.com").rstrip("/")

    # Approved third-party embed origins (empty by default).
    external_embed_origins: list[str] = field(default_factory=lambda: _list("EXTERNAL_EMBED_ORIGINS"))

    # Mega: the browser streams + decrypts directly from Mega (fast, no server bandwidth). This server-side relay is only
    # a fallback for clients without service workers (e.g. iOS Telegram). Set MEGA_PROXY=false to turn it off.
    mega_proxy: bool = _bool("MEGA_PROXY", True)

    # Security / networking
    allowed_ports: tuple[int, ...] = (80, 443, 8080, 8443, 8000, 8888)
    allow_private_targets: bool = _bool("ALLOW_PRIVATE_TARGETS", False)  # keep False in production
    # If the server's DNS fails or answers with a private/non-public IP for a public host (VPN/filter DNS, fake-IP,
    # broken resolver), re-resolve via DNS-over-HTTPS. Results must still be public, so SSRF protection is unchanged.
    doh_fallback: bool = _bool("DOH_FALLBACK", True)
    doh_endpoints: list[str] = field(default_factory=lambda: _list("DOH_ENDPOINTS") or ["https://1.1.1.1/dns-query", "https://8.8.8.8/resolve"])
    probe_timeout: float = float(os.getenv("PROBE_TIMEOUT", "8"))
    max_redirects: int = _int("MAX_REDIRECTS", 3)
    rate_resolve: int = _int("RATE_RESOLVE_PER_MIN", 20)
    rate_default: int = _int("RATE_DEFAULT_PER_MIN", 120)

    @property
    def dev(self) -> bool:
        return self.env == "development"


settings = Settings()
