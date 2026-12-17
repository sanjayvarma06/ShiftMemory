"""The Hindsight SDK boundary for ShiftMemory writes and reads."""
from __future__ import annotations
from contextlib import closing
from datetime import datetime, timezone
import os
import re
from uuid import uuid4

from hindsight_client import Hindsight
from dotenv import load_dotenv

from .database import connect
from .privacy import redact_outbound


def client_settings():
    load_dotenv()
    return Hindsight(base_url=os.environ["HINDSIGHT_BASE_URL"],
                     api_key=os.environ["HINDSIGHT_API_KEY"], timeout=25), os.environ["BANK_ID"]


def private_text(content: str, guest_name: str | None = None) -> str:
    """Replace guest names with IDs and remove phones from external text."""
    with closing(connect()) as conn:
        guests = {row["name"].casefold(): row["id"]
                  for row in conn.execute("SELECT id,name FROM guests")}
    if guest_name:
        guests.setdefault(guest_name.casefold(), "unknown")
    if guests:
        names = "|".join(map(re.escape, sorted(guests, key=len, reverse=True)))
        content = re.sub(
            rf"(?<!\w)(?:{names})(?!\w)",
            lambda match: f"guest ID {guests[match[0].casefold()]}",
            content, flags=re.I,
        )
    content = re.sub(r"\b(?:Mr|Ms|Mrs|Miss|Dr)\.?\s+[A-Z][\w'-]+", "guest ID unknown", content)
    return redact_outbound(content)


def retain(content: str, receipt: str | None = None) -> str | None:
    try:
        sdk, bank = client_settings()
        options = {"tags": [f"shiftmemory-event-{receipt}"]} if receipt else {}
        with sdk as client:
            result = client.retain(bank_id=bank, content=redact_outbound(content),
                                timestamp=datetime.now(timezone.utc), retain_async=False, **options)
        if not result.success:
            return "Memory save failed. The record is saved in SQLite."
    except Exception as error:
        return f"Memory save failed: {type(error).__name__}. The record is saved in SQLite."
    return None


def store_event(content: str, guest_name: str | None = None) -> dict:
    receipt = uuid4().hex
    warning = retain(private_text(content, guest_name), receipt)
    return {"memory_message": warning, "memory_receipt": None if warning else receipt}


def recall_evidence(query, *, rooms=(), guest_id=None, category=None, receipt=None):
    """Return only matching evidence and distinguish failed retrieval from no history."""
    try:
        sdk, bank = client_settings()
        options = {"tags": [f"shiftmemory-event-{receipt}"], "tags_match": "any_strict"} if receipt else {}
        with sdk as client:
            response = client.recall(bank_id=bank, query=private_text(query), include_chunks=True,
                                  budget="mid", max_tokens=1400, **options)
    except Exception as error:
        return {"memories": [], "memory_status": "failed",
                "memory_error": f"Hindsight recall failed: {type(error).__name__}."}
    chunks = response.chunks or {}
    found = []
    for result in response.results:
        source = chunks.get(result.chunk_id)
        evidence = source.text if source else result.text
        if rooms and not any(re.search(rf"\broom\s+{room}\b", evidence, re.I) for room in rooms):
            continue
        if guest_id is not None and not re.search(rf"\bguest\s+id\s+{guest_id}\b", evidence, re.I):
            continue
        if category and not re.search(rf"\b{re.escape(category)}\b", evidence, re.I):
            continue
        if evidence not in found:
            found.append(evidence)
    return {"memories": found, "memory_status": "ready" if found else "no_history"}


def reflect_pattern(query, evidence):
    try:
        sdk, bank = client_settings()
        with sdk as client:
            response = client.reflect(
                bank_id=bank, query=private_text(query), include_facts=True, max_tokens=450,
                context="Explain only patterns supported by the following evidence. "
                        "If evidence conflicts, show both accounts and ask staff to verify.\n"
                        + private_text("\n".join(evidence)),
            )
        if not response.based_on:
            return {"reflection_notice": "Hindsight returned no supporting facts for a reflection."}
        return {"reflection": response.text}
    except Exception as error:
        return {"reflection_error": f"Hindsight reflect failed: {type(error).__name__}."}
