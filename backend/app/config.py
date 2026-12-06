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
    menu_button_text: str = os.getenv("MENU_BUTTON_TEXT", "Open XStrem")
    init_data_max_age: int = _int("INIT_DATA_MAX_AGE", 86400)

    # Admin
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "")
    admin_token_ttl: int = _int("ADMIN_TOKEN_TTL", 8 * 3600)

    # SaveFiles (official API: https://savefiles.com/api.html). These are the defaults;
    # everything except SAVEFILES_HOSTS can be overridden from the admin panel (stored in MongoDB).
    savefiles_hosts: list[str] = field(default_factory=lambda: _list("SAVEFILES_HOSTS") or ["savefiles.com", "www.savefiles.com"])
    savefiles_api_base: str = os.getenv("SAVEFILES_API_BASE", "https://savefiles.com/api").rstrip("/")
    savefiles_api_key: str = os.getenv("SAVEFILES_API_KEY", "")
    savefiles_info_path: str = os.getenv("SAVEFILES_INFO_PATH", "/file/info?file_code={code}")
    # Authorized-delivery endpoint (returns result.versions[] / result.hls_direct). Confirm it in api.html.
    savefiles_play_path: str = os.getenv("SAVEFILES_PLAY_PATH", "/file/direct_link?file_code={code}")
    savefiles_account_path: str = os.getenv("SAVEFILES_ACCOUNT_PATH", "/account/info")
    # Playback mode: auto (API first, embed fallback) | api | embed
    savefiles_mode: str = os.getenv("SAVEFILES_MODE", "auto")
    savefiles_embed_template: str = os.getenv("SAVEFILES_EMBED_TEMPLATE", "https://streamhls.to/e/{code}")
    # Hosts an embed template may point to (also allowed in the CSP frame-src)
    savefiles_embed_hosts: list[str] = field(default_factory=lambda: _list("SAVEFILES_EMBED_HOSTS") or ["streamhls.to"])
    # Moderation defaults (admin panel overrides). Approval + verification are ON by default.
    savefiles_require_approval: bool = _bool("SAVEFILES_REQUIRE_APPROVAL", True)
    savefiles_allow_unverified: bool = _bool("SAVEFILES_ALLOW_UNVERIFIED", False)
    savefiles_auth_mode: str = os.getenv("SAVEFILES_AUTH_MODE", "query")  # query | bearer | header
    savefiles_key_param: str = os.getenv("SAVEFILES_KEY_PARAM", "key")
    savefiles_field_title: str = os.getenv("SAVEFILES_FIELD_TITLE", "file_title")
    savefiles_field_thumb: str = os.getenv("SAVEFILES_FIELD_THUMB", "player_img")
    savefiles_field_duration: str = os.getenv("SAVEFILES_FIELD_DURATION", "file_length")

    # Security / networking
    allowed_ports: tuple[int, ...] = (80, 443, 8080, 8443, 8000, 8888)
    allow_private_targets: bool = _bool("ALLOW_PRIVATE_TARGETS", False)  # keep False in production
    probe_timeout: float = float(os.getenv("PROBE_TIMEOUT", "8"))
    max_redirects: int = _int("MAX_REDIRECTS", 3)
    rate_resolve: int = _int("RATE_RESOLVE_PER_MIN", 20)
    rate_default: int = _int("RATE_DEFAULT_PER_MIN", 120)

    @property
    def dev(self) -> bool:
        return self.env == "development"


settings = Settings()
