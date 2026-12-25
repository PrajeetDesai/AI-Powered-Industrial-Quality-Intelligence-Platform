"""Who may use the API.

Without a key the API answers programs on this computer only. With INDUSTRIAL_AI_API_KEY set, every call needs that key in the
X-API-Key header, or the session cookie a browser gets after signing in with it. INDUSTRIAL_AI_INGEST_KEY is a second, weaker
key for gateways: it may send sensor readings and nothing else. Keys live in the environment or .env, never in the database."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import time
from urllib.parse import quote, urlsplit

from fastapi import Request

from backend.core import config
from backend.core.config import LOCAL

log = logging.getLogger("industrial_ai.security")
COOKIE, HEADER = "industrial_ai_session", "X-API-Key"
MIN_KEY = 16
OPEN = {"/api/health", "/api/session"}  # everything else below /api needs the key
INGEST = ("POST", "/api/sensors/readings")


def setup_problem() -> str | None:
    """A configuration that must not go live, in words for the person who starts the program."""
    for name, key in (("INDUSTRIAL_AI_API_KEY", config.API_KEY), ("INDUSTRIAL_AI_INGEST_KEY", config.INGEST_KEY)):
        if key and len(key) < MIN_KEY:
            return f"{name} is too short. Use at least {MIN_KEY} characters, for example from: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
    if config.INGEST_KEY and not config.API_KEY:
        return "INDUSTRIAL_AI_INGEST_KEY only works together with INDUSTRIAL_AI_API_KEY. Set both."
    if config.API_KEY and config.API_KEY == config.INGEST_KEY:
        return "INDUSTRIAL_AI_API_KEY and INDUSTRIAL_AI_INGEST_KEY must be different."
    if config.HOST not in LOCAL and not config.API_KEY:
        return f"INDUSTRIAL_AI_HOST={config.HOST} opens the platform to the network. Set INDUSTRIAL_AI_API_KEY first (see .env.example)."
    return None


def _same(given: str | None, key: str) -> bool:
    return bool(given and key) and hmac.compare_digest(given.encode(), key.encode())


def _sign(expiry: str) -> str:
    return hmac.new(config.API_KEY.encode(), f"session:{expiry}".encode(), hashlib.sha256).hexdigest()


def new_session() -> str:
    """Signed expiry time. It holds no secret, and changing the key ends every session."""
    expiry = str(int(time.time()) + config.SESSION_HOURS * 3600)
    return f"{expiry}.{_sign(expiry)}"


def signed_in(request: Request) -> bool:
    if not config.API_KEY or _same(request.headers.get(HEADER), config.API_KEY):
        return True
    expiry, _, signature = request.cookies.get(COOKIE, "").partition(".")
    return expiry.isdigit() and int(expiry) > time.time() and _same(signature, _sign(expiry))


async def key_is_valid(key: str, request: Request) -> bool:
    if _same(key, config.API_KEY):
        return True
    await refused(request)
    return False


async def refused(request: Request) -> None:
    log.warning("wrong key from %s for %s %s", request.client.host if request.client else "?", request.method, quote(request.url.path))
    await asyncio.sleep(1)  # slows down guessing


def _host(value: str) -> str:
    try:
        return (urlsplit(f"//{value}").hostname or "").lower()
    except ValueError:
        return ""


async def check(request: Request) -> tuple[int, str] | None:
    """Return (status, reason) when the request must be refused."""
    path, host = request.url.path, request.headers.get("host", "")
    if not config.API_KEY:
        if not request.client or request.client.host not in LOCAL:
            return 403, "Without an API key the platform only answers this computer. Set INDUSTRIAL_AI_API_KEY to allow others."
        # A website can point its own name at 127.0.0.1 to reach local programs; its name then shows up here.
        if _host(host) not in LOCAL | {config.HOST} | {urlsplit(o).hostname for o in config.CORS_ORIGINS}:
            return 403, f"Unknown host name '{_host(host)}'."
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD", "OPTIONS") and origin not in (*config.CORS_ORIGINS, f"{request.url.scheme}://{host}"):
        return 403, "Requests from other websites are not allowed. Add the address to INDUSTRIAL_AI_CORS_ORIGINS if it is yours."
    if not config.API_KEY or not path.startswith("/api/") or path in OPEN or signed_in(request):
        return None
    given = request.headers.get(HEADER)
    if _same(given, config.INGEST_KEY):
        return None if (request.method, path) == INGEST else (403, "This key may only send sensor readings.")
    if given:
        await refused(request)
        return 401, "The access key is wrong."
    return 401, "Sign in, or send the access key in the X-API-Key header."
