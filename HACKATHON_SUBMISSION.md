# ShiftMemory submission pack

## One-line pitch

**ShiftMemory is an evidence-first handover copilot that prevents hotel teams from repeating failed fixes and losing guest promises between shifts.**

## The judge flow - 90 seconds

1. **0-15 seconds - stakes.** Open `/showcase`. Explain that a hotel receptionist inherits scattered promises, partial repair notes, and room history at every shift change. Introduce the fictional Room 207 rescue story.
2. **15-35 seconds - structured action.** Open `/operations` with a fictional staff token. Log a complaint in natural language. If provider extraction is unavailable, demonstrate that it becomes a correctable draft instead of an invented operational fact. Complete the draft with a real inventory room, category, promise, and deadline.
3. **35-55 seconds - accountable handover.** Select Morning, Evening, or Night. Show the Today queue, overdue/due-soon work, repeat-fault warnings, task ownership, and the complaint timeline. Record a repair; show that it is *awaiting verification*, not automatically resolved.
4. **55-75 seconds - memory with a safety boundary.** Open the complaint's **Evidence ledger**. Explain that SQLite is the source of current truth and Hindsight is supporting experience. Cancel or amend a fictional record and show that obsolete, correction, superseded, or unprovenanced memories are suppressed from operational advice.
5. **75-90 seconds - outcome.** Use the Ask quick actions or room recommendations. Toggle Memory OFF and show that local guest history, room history, tasks, briefing, and recommendations still work. Close on the loop: **log -> brief -> verify -> learn -> prevent repeat harm**.

## Technical evidence checklist

- `python -m unittest discover -s tests -v` passes using temporary SQLite databases and mocked provider boundaries.
- `/health` returns `{"status":"ok"}` without provider credentials.
- `/demo-capabilities` returns only booleans and never secrets or bank IDs.
- A protected demo requires distinct strong staff and admin bearer tokens; Reset Demo additionally requires administrator permission and explicit protected-demo mode.
- Complaint drafts cannot become open complaints until room, category, and meaningful description validate against the room inventory.
- Only a verified lasting **repair** clears a repeat fault. Service and workaround outcomes do not.
- Recall, recommendation, Ask, briefing, and reflection receive only current events with a ready local provenance record. Cancelled, amended, superseded, correction, and unprovenanced events are excluded.

## Hindsight story - say this precisely

Hindsight is used for durable experience evidence, while SQLite owns the exact current operational state. Each retained event has a stable event marker and local provenance. On recall, ShiftMemory checks the marker against the local ledger and source revision before passing it to operational logic. Cloud records are not claimed to be physically deleted: cancelled or corrected records are retained for history but are not allowed to affect current recommendations.

## Submission copy

### Project description

ShiftMemory helps hotel reception teams make safe decisions during shift handovers. It converts a complaint into a structured lifecycle, carries promises and deadlines into a selected shift, links tasks and repair outcomes, detects repeat faults, and recommends rooms using current operational facts. Hindsight makes the system improve from past experience, but never replaces the source of truth: recalled evidence must be locally provenanced and still current before it is used.

### Impact

The demo focuses on one high-frequency moment: a receptionist taking over a guest issue. It avoids repeating failed repairs, makes commitments visible, protects guest privacy through redaction and ID-based external memory, and keeps core workflows useful when optional AI services are unavailable.

### Suggested public post

We built ShiftMemory for the moment a hotel shift changes and a guest's urgent promise risks being lost. The system keeps the current fact in SQLite, uses Hindsight for verified operational experience, and refuses to let stale or cancelled memory drive a new decision. Our live story: log -> brief -> verify -> learn -> prevent repeat harm.

## Recording checklist

- Use only fictional data, a disposable SQLite database, and a disposable Hindsight bank.
- Do not show bearer tokens, environment variables, bank IDs, provider dashboards, or raw request headers.
- Capture the public showcase, one operations walkthrough, and the Evidence ledger.
- State provider availability honestly. A demo with memory disabled is still valid for local workflows; do not imply a recall occurred when it did not.
- Include a short closing slide: *"Hindsight preserves experience; SQLite decides what is currently true."*
