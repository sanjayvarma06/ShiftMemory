"""Remove phone numbers from text before it leaves ShiftMemory."""
import re


PHONE = re.compile(
    r"(?<!\w)(?:\(\d{3}\)[ \t-]*|\d{3}[ \t-]+)\d{4}[ \t-]+\d{4}(?!\w)"
    r"|(?<!\w)(?:(?:\+\d{1,3}|1)[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]*\d{3}[ .-]*\d{4}(?!\w)"
    r"|(?<!\w)(?:\+\d{1,3}[ .-])?\d{5}[ .-]+\d{5}(?!\w)"
    r"|(?<!\w)\+?\d{7,15}(?!\w)"
)


def redact_phones(text: str) -> str:
    return PHONE.sub("[phone removed]", text)
