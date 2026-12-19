"""Groq extraction using the official SDK and strict JSON validation."""
from __future__ import annotations
import json, os
from dotenv import load_dotenv
from groq import Groq
from .schemas import ComplaintExtract
from .privacy import redact_outbound

SYSTEM = """Extract hotel complaint JSON. Keys: room (integer or null), guest_name (string or null), category (ac,wifi,water,cleaning,noise,other or null), description, promise, deadline. Use ISO 8601 for explicit timestamps and preserve relative deadlines (e.g. 'in 2 hours'). Never invent missing facts."""


def groq_configured() -> bool:
    """Expose a non-secret capability flag for the UI and demo showcase."""
    load_dotenv()
    return bool(os.getenv("GROQ_API_KEY"))

def extract_complaint(text: str) -> ComplaintExtract:
    load_dotenv()
    text = redact_outbound(text)
    if not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("Groq is unavailable. Complete the saved complaint below.")
    client = Groq(api_key=os.environ['GROQ_API_KEY'], max_retries=0)
    last_error: Exception | None = None
    for _ in range(2):
        try:
            response = client.chat.completions.create(model=os.getenv('GROQ_MODEL','openai/gpt-oss-120b'), messages=[{'role':'system','content':SYSTEM},{'role':'user','content':text}], response_format={'type':'json_object'}, temperature=0)
            return ComplaintExtract.model_validate(json.loads(response.choices[0].message.content or '{}'))
        except Exception as error:
            last_error = error
    raise RuntimeError(f"Groq extraction failed: {type(last_error).__name__}")
