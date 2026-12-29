"""Write the deterministic OpenAPI snapshot used by the typed client.

Usage (from services/api):  python -m app.export_openapi <path>
The document is rendered with sorted keys and a trailing newline so a diff is
meaningful and regeneration is byte-stable.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .main import create_app


def render_openapi() -> str:
    schema = create_app().openapi()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    target = Path(argv[1]) if len(argv) > 1 else Path("openapi.json")
    target.write_text(render_openapi(), encoding="utf-8", newline="\n")
    print(target)
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main(sys.argv))
