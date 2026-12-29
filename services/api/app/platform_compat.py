"""Platform compatibility for the async database driver.

psycopg's async connections cannot run on the Proactor event loop that Windows
uses by default. Selecting the selector loop is the documented requirement for
Windows; on every other platform this is a no-op.
"""
from __future__ import annotations

import asyncio
import sys
import warnings

_APPLIED = False


def ensure_windows_selector_loop() -> None:
    global _APPLIED
    if _APPLIED or sys.platform != "win32":
        return
    policy_type = None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        policy_type = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
        if policy_type is None:  # pragma: no cover - Python without the Windows policy
            return
        asyncio.set_event_loop_policy(policy_type())
    _APPLIED = True


def selector_loop() -> asyncio.AbstractEventLoop:
    """Uvicorn custom `--loop` target: always a selector loop.

    uvicorn 0.58 selects `ProactorEventLoop` on Windows for its own asyncio
    factory, which psycopg's async pool cannot use. Pass this module path as
    `--loop`; uvicorn imports it and calls it with no arguments.
    """
    return asyncio.SelectorEventLoop()
