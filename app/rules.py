"""Deterministic hotel rules; the LLM never decides operational state."""
from datetime import datetime, timedelta
from .database import connect
"""Deterministic fault rules for SQLite complaint and outcome history."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

FAILED = {"failed", "did_not_last", "worked, did not last", "did not last"}
CONFIRMED = {"worked", "confirmed", "fixed", "resolved", "successful"}

def stamp(value):
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        date = date.astimezone() if "T" in value else date.replace(tzinfo=timezone.utc)
    return date.astimezone(timezone.utc)


def fault_states(complaints, outcomes, now=None):
    """Group faults by room/category and count only since the last lasting repair."""
    now = now or datetime.now(timezone.utc)
    period = timedelta(days=30)
    groups = defaultdict(list)
    by_complaint = defaultdict(list)
    for outcome in outcomes:
        by_complaint[outcome["complaint_id"]].append(outcome)
    for complaint in complaints:
        if complaint["room"] is not None and complaint["status"] != "needs_details":
            groups[complaint["room"], complaint["category"]].append(complaint)

    states = []
    for (room, category), items in sorted(groups.items()):
        reports = sorted(((stamp(row["created_at"]), row["id"]), row) for row in items)
        attempts = []
        lasting = None
        for _, report in reports:
            for outcome in by_complaint[report["id"]]:
                when = stamp(outcome["created_at"])
                position = when, report["id"]
                result = outcome["result"].casefold().strip()
                confirmed = outcome["action_type"] == "repair" and result in CONFIRMED
                returned = confirmed and any(
                    position < other_key and other_key[0] <= when + period
                    for other_key, other in reports if other["id"] != report["id"]
                )
                failed = result in FAILED or returned
                attempt = {**outcome, "assessment": "did not last" if returned else outcome["result"]}
                attempts.append((position, failed, attempt))
                if confirmed and not returned and (lasting is None or position > lasting[0]):
                    lasting = position, attempt

        cutoff = lasting[0] if lasting else (datetime.min.replace(tzinfo=timezone.utc), 0)
        recent_reports = [row for key, row in reports if key > cutoff and now - period <= key[0] <= now]
        failures = [row for key, failed, row in sorted(attempts, key=lambda item: item[0])
                    if failed and key > cutoff and now - period <= key[0] <= now]
        latest_report, latest = reports[-1]
        # A reopened/open report is an authoritative current fact even when its
        # original created_at predates the last repair.
        active = any(row["status"] in ("open", "in_progress", "awaiting_verification", "awaiting_check")
                     for row in items)
        resolution = lasting[1] if lasting and latest_report <= cutoff and not active else None
        service_completed = any(
            outcome["action_type"] == "service" and outcome["result"].casefold().strip() in CONFIRMED
            for outcome in by_complaint[latest["id"]]
        )
        states.append({
            "room": room, "category": category,
            "warning": len(failures) >= 2 or len(recent_reports) >= 3,
            "complaint_count": len(recent_reports),
            "complaints": recent_reports, "failed_attempts": failures,
            "resolution": resolution,
            "unresolved": bool((recent_reports or active) and resolution is None and not service_completed),
        })
    return states
def repeat_faults() -> list[dict]:
    cutoff = (datetime.now() - timedelta(days=30)).isoformat()
    with connect() as conn:
        rows = conn.execute("""SELECT c.room,c.category,COUNT(*) AS complaints,
          SUM(CASE WHEN o.result IN ('failed','worked, did not last') THEN 1 ELSE 0 END) AS failures
          FROM complaints c LEFT JOIN outcomes o ON o.complaint_id=c.id
          WHERE c.created_at >= ? GROUP BY c.room,c.category
          HAVING complaints >= 3 OR failures >= 2""", (cutoff,)).fetchall()
    return [dict(row) for row in rows]
