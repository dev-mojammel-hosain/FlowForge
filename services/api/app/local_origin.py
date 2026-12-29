"""Strict origin policy for the loopback inference provider.

The configured inference origin is exactly ``http://127.0.0.1:<configured
port>``. The port comes from trusted configuration, never from the submitted
URL, so a candidate string can never widen the allowed destination.

The exact spelling is compared before parsing. ``urlsplit`` normalises away tabs
and strips leading control characters, so a candidate that only becomes valid
after normalisation (``" http://..."``, ``"ht\\ttp://..."``) is refused instead
of being silently repaired. Only the numeric IPv4 loopback address is accepted:
``localhost``, ``[::1]``, shortened or decimal IPv4 forms, credentials, a path,
a query, a fragment and every other scheme are refused.

This module performs no DNS lookup and no network call, so the policy is
enforced before any transport exists.
"""
from __future__ import annotations

from urllib.parse import urlsplit

LOOPBACK_HOST = "127.0.0.1"
LOOPBACK_SCHEME = "http"
MIN_PORT = 1024
MAX_PORT = 65535


def require_local_origin(value: object, *, allowed_port: object) -> str:
    """Return the canonical loopback origin or raise ``ValueError``.

    ``allowed_port`` is the trusted policy value. A bool, a float, a string or an
    out-of-range integer is refused rather than coerced, and the failure message
    names the policy instead of echoing the rejected candidate.
    """
    if type(allowed_port) is not int or not MIN_PORT <= allowed_port <= MAX_PORT:
        raise ValueError("the local provider port policy must be an integer port between 1024 and 65535")
    canonical = f"{LOOPBACK_SCHEME}://{LOOPBACK_HOST}:{allowed_port}"
    if not isinstance(value, str) or value != canonical:
        raise ValueError(f"the local provider origin must be exactly {canonical}")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as exc:  # pragma: no cover - defenced by the exact match above
        raise ValueError(f"the local provider origin must be exactly {canonical}") from exc
    if (
        parts.scheme != LOOPBACK_SCHEME
        or parts.hostname != LOOPBACK_HOST
        or port != allowed_port
        or parts.username is not None
        or parts.password is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise ValueError(f"the local provider origin must be exactly {canonical}")
    return canonical
