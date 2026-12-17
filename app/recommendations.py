"""Rank vacant rooms using current room facts and optional SQLite fault evidence."""
import re

FLOOR_REQUEST = re.compile(r"\b(high(?:er)?[- ]floor|upper[- ]floor)\b")


def rank_rooms(rooms, request, states):
    text = request.casefold()
    wheelchair = bool(re.search(r"\b(wheelchair|accessible|accessibility)\b", text))
    quiet = "quiet" in text or "low noise" in text
    high = bool(FLOOR_REQUEST.search(text))
    away = bool(re.search(r"(?:away|far) from (?:the )?lift", text))
    views = [view for view in ("garden", "city", "courtyard", "hill", "street")
             if f"{view} view" in text]
    highest = max((room["floor"] for room in rooms), default=0)
    ranked, rejected = [], []
    for room in rooms:
        number = room["number"]
        faults = [state for state in states if state["room"] == number]
        warnings = [state for state in faults if state["warning"]]
        unresolved = [state for state in faults if state["unresolved"]]
        if room["status"] != "vacant":
            rejected.append({"room": number, "reason": "Occupied.", "evidence": []})
            continue
        if wheelchair and "wheelchair accessible" not in room["description"].casefold():
            rejected.append({"room": number, "reason": "Room description does not list wheelchair access.", "evidence": []})
            continue
        if warnings:
            rejected.append({"room": number, "reason": "Repeat fault: " + ", ".join(x["category"] for x in warnings),
                             "evidence": warnings})
            continue
        matches = []
        if wheelchair:
            matches.append("Wheelchair accessible")
        if wheelchair and "grab rails" in room["description"].casefold():
            matches.append("Grab rails for added accessibility")
        if quiet and room["noise"] == "low":
            matches.append("Low noise in the room listing")
        if high and room["floor"] == highest:
            matches.append("Highest floor")
        if away and not room["near_lift"]:
            matches.append("Away from the lift")
        if room["view"].casefold() in views:
            matches.append(f"{room['view']} view")
        ranked.append(((bool(unresolved), -len(matches), number), {
            "room": number, "description": room["description"],
            "reason": "; ".join(matches) or "Vacant and meets the required filters.",
            "evidence": unresolved,
            "history": "unavailable" if not faults else "recorded",
        }))
    ranked.sort(key=lambda entry: entry[0])
    selected = [room for _, room in ranked[:3]]
    rejected.extend({"room": room["room"],
                     "reason": ("Unresolved fault lowered suitability." if priority[0] else "Ranked below the top three by preference match and room number."),
                     "evidence": room["evidence"]} for priority, room in ranked[3:])
    return {"recommendations": selected, "rejected": rejected}
