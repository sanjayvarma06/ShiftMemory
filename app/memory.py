"""Real Hindsight adapter. Failures are returned, never replaced by mock memory."""
from __future__ import annotations
import os
from datetime import datetime, timezone
from hindsight_client import Hindsight
from dotenv import load_dotenv
from .privacy import redact_phones

def retain(content: str) -> str | None:
    load_dotenv()
    try:
        with Hindsight(base_url=os.environ['HINDSIGHT_BASE_URL'], api_key=os.environ['HINDSIGHT_API_KEY']) as client:
            result = client.retain(bank_id=os.environ['BANK_ID'], content=redact_phones(content), timestamp=datetime.now(timezone.utc), retain_async=False)
            if not result.success:
                return "Memory save failed. The record is saved in SQLite."
        return None
    except Exception as error:
        return f"Memory save failed: {type(error).__name__}"
