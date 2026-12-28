"""Entrypoint launched by Tauri (or developers) to run the local FastAPI backend."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure backend directory is on sys.path regardless of working directory.
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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
