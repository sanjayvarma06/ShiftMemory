"""Run one real Hindsight retain-and-recall check for the configured bank.

Run this only with real Hindsight credentials in .env:
    .venv\\Scripts\\python memory_check.py
"""

from __future__ import annotations

import argparse
import math
import time
from datetime import datetime, timezone
from uuid import uuid4

from dotenv import load_dotenv
from hindsight_client import Hindsight
import os


def require_setting(name: str) -> str:
    """Read one required setting without printing its value."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing {name}. Add it to .env before running this check.")
    return value


def parse_arguments() -> argparse.Namespace:
    """Read the bounded polling timeout from the command line."""
    parser = argparse.ArgumentParser(description="Verify real Hindsight retain and recall.")
    parser.add_argument(
        "--max-wait-seconds",
        type=int,
        default=180,
        help="Maximum time to wait for a recalled source chunk (default: 180).",
    )
    return parser.parse_args()


def main() -> None:
    """Store one uniquely labelled test memory, then wait for recall."""
    arguments = parse_arguments()
    if arguments.max_wait_seconds < 5:
        raise RuntimeError("--max-wait-seconds must be at least 5.")

    load_dotenv()
    bank_id = require_setting("BANK_ID")
    marker = (
        "ShiftMemory Stage 1 verification: room 999 AC test, "
        f"tracking code {uuid4()}."
    )

    with Hindsight(
        base_url=require_setting("HINDSIGHT_BASE_URL"),
        api_key=require_setting("HINDSIGHT_API_KEY"),
    ) as client:
        client.retain(
            bank_id=bank_id,
            content=marker,
            timestamp=datetime.now(timezone.utc),
            retain_async=False,
        )
        print("Retain: PASS")

        attempts = max(1, math.ceil(arguments.max_wait_seconds / 5))
        for attempt in range(1, attempts + 1):
            response = client.recall(
                bank_id=bank_id,
                query=marker,
                include_chunks=True,
            )
            chunks = response.chunks or {}
            source_contains_marker = any(marker in chunk.text for chunk in chunks.values())
            if source_contains_marker:
                print(f"Recall: PASS (attempt {attempt})")
                return
            if attempt < attempts:
                time.sleep(5)

        raise RuntimeError(
            f"Recall did not return a source chunk after {arguments.max_wait_seconds} seconds."
        )


if __name__ == "__main__":
    main()
