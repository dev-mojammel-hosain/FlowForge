"""FlowForge R01. Strict base-origin validation with no DNS or HTTP calls."""

from urllib.parse import urlsplit


def require_local_origin(value: str, *, allowed_port: int) -> str:
    """Pass the port from trusted policy independently of the submitted URL."""
    if type(allowed_port) is not int or not 1 <= allowed_port <= 65535:
        raise ValueError("Invalid local provider port policy")
    # Exact spelling before parsing. Parsers can strip tabs and other characters.
    canonical = f"http://127.0.0.1:{allowed_port}"
    if type(value) is not str or value != canonical:
        raise ValueError("Invalid local provider origin")
    parts = urlsplit(value)
    if parts.hostname != "127.0.0.1" or parts.scheme != "http" or parts.port != allowed_port:
        raise ValueError("Invalid local provider origin")
    return canonical
