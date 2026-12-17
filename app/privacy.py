"""Remove phone numbers from text before it leaves ShiftMemory."""
import re
import os


PHONE = re.compile(
    r"(?<!\w)(?:\(\d{3}\)[ \t-]*|\d{3}[ \t-]+)\d{4}[ \t-]+\d{4}(?!\w)"
    r"|(?<!\w)(?:(?:\+\d{1,3}|1)[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]*\d{3}[ .-]*\d{4}(?!\w)"
    r"|(?<!\w)(?:\+\d{1,3}[ .-])?\d{5}[ .-]+\d{5}(?!\w)"
    r"|(?<!\w)\+?\d{7,15}(?!\w)"
)


def redact_phones(text: str) -> str:
    return PHONE.sub("[phone removed]", text)


def redact_outbound(text: str) -> str:
    """Strip configured secrets and recognizable Groq tokens from message text."""
    for name in ("GROQ_API_KEY", "HINDSIGHT_API_KEY"):
        key = os.getenv(name)
        if key and len(key) >= 8:
            text = text.replace(key, "[secret removed]")
    text = re.sub(r"\bgsk_[A-Za-z0-9_-]{12,}\b", "[secret removed]", text)
    return redact_phones(text)
