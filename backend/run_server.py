"""Entrypoint launched by Tauri (or developers) to run the local FastAPI backend."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Ensure backend directory and any on-demand AI runtime packages are on sys.path.
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_appdata = os.environ.get("APPDATA")
_pkg_root = Path(os.environ.get("PYHACKS_PACKAGES_DIR") or (Path(_appdata) / "PyHacks" / "packages" if _appdata else Path.home() / ".pyhacks" / "packages"))
if _pkg_root.is_dir():
    for _sub in sorted(_pkg_root.iterdir()):
        if _sub.is_dir() and str(_sub) not in sys.path:
            sys.path.insert(0, str(_sub))

import uvicorn  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PyHacks local FastAPI server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        log_level=args.log_level,
        access_log=False,
    )


if __name__ == "__main__":
    main()
