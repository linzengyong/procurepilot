from __future__ import annotations

from urllib.parse import urlsplit

FORBIDDEN_SCHEMES = frozenset(
    {"file", "data", "javascript", "chrome", "chrome-extension", "about", "blob", "ftp", "view-source"}
)


def normalize_origin(url: str) -> str | None:
    """Return an exact scheme://host:port origin for an http(s) URL, else None."""
    if not isinstance(url, str):
        return None
    candidate = url.strip()
    if not candidate or any(ch.isspace() for ch in candidate):
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    host = parsed.hostname
    if not host:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    normalized_host = host.lower()
    if ":" in normalized_host and not normalized_host.startswith("["):
        normalized_host = f"[{normalized_host}]"
    return f"{scheme}://{normalized_host}:{port}"


def origin_from_base_url(base_url: str) -> str:
    origin = normalize_origin(base_url)
    if origin is None:
        raise ValueError("allowed origin base URL must be an absolute http(s) URL")
    return origin


def exact_origin_allowed(url: str, allowed_origins: frozenset[str] | set[str]) -> bool:
    origin = normalize_origin(url)
    return origin is not None and origin in allowed_origins
