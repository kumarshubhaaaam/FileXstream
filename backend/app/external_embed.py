"""Operator-approved HTTPS embed origins; no proxying or frame-policy bypass."""
import re
from urllib.parse import urlsplit

from .config import settings

_HOST = re.compile(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$', re.ASCII)


def allowed_origins() -> tuple[str, ...]:
    origins = []
    own_host = urlsplit(settings.public_url).hostname if getattr(settings, 'public_url', '') else None
    for raw in settings.external_embed_origins:
        try:
            p = urlsplit(raw)
            host = p.hostname or ''
            if (p.scheme == 'https' and _HOST.fullmatch(host) and p.netloc.lower() == host
                    and p.path in ('', '/') and not p.query and not p.fragment
                    and host != own_host and host != 'localhost' and not host.endswith(('.local', '.localhost', '.internal'))):
                origins.append('https://' + host)
        except ValueError:
            continue
    return tuple(dict.fromkeys(origins))


def is_allowed(url: str) -> bool:
    try:
        p = urlsplit(url)
        return (p.scheme == 'https' and p.netloc.lower() == (p.hostname or '')
                and 'https://' + (p.hostname or '') in allowed_origins()
                and not any(c in url for c in ('\\', '\r', '\n', '\t')))
    except ValueError:
        return False
