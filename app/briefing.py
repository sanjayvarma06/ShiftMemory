"""Classify active complaints and tasks using actual deadline timestamps."""
import re
from datetime import datetime, timedelta, timezone


def parse_deadline(value, base):
    """Accept ISO timestamps and relative deadlines from older complaint/task rows."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo:
            return parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError:
        relative = re.fullmatch(r"(?:in\s+)?(-?\d+)\s+(minutes?|hours?|days?)(\s+ago)?", value.strip(), re.I)
        if not relative:
            return None
        quantity, unit, ago = relative.groups()
        amount = -abs(int(quantity)) if ago else int(quantity)
        return base + timedelta(**{unit.lower().rstrip("s") + "s": amount})


def group_briefing(items, now):
    groups = {"overdue": [], "due_soon": [], "open": [], "awaiting_check": []}
    ranked = []
    for item in items:
        if item["status"] not in ("open", "in_progress", "awaiting_verification", "awaiting_check"):
            continue
        base = now
        if item["kind"] == "complaint" and item["created_at"]:
            try:
                base = datetime.fromisoformat(item["created_at"])
                if base.tzinfo is None and "T" not in item["created_at"]:
                    base = base.replace(tzinfo=timezone.utc)
                if base.tzinfo:
                    base = base.astimezone().replace(tzinfo=None)
            except ValueError:
                pass
        deadline = parse_deadline(item["deadline"], base)
        ranked.append((deadline or datetime.max, item))
    for deadline, item in sorted(ranked, key=lambda pair: pair[0]):
        if item["status"] in ("awaiting_check", "awaiting_verification"):
            group = "awaiting_check"
        elif deadline < now:
            group = "overdue"
        elif deadline <= now + timedelta(hours=4):
            group = "due_soon"
        else:
            group = "open"
        groups[group].append(item)
    return groups
