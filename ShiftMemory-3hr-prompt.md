# ShiftMemory: 3-hour build

You are a senior Python and AI engineer. Build and deploy a working web app. I am one person with 3 hours, so speed and a reliable demo matter more than extra features. Write simple, readable code that I can explain to judges.

## Working rules
1. Build in the 4 steps in section 10, in order. After each step, run it yourself, tell me in under 5 lines what works and how to check it, commit, then wait for my "go".
2. Do not add anything not listed here.
3. If something is unclear, pick the simplest option, tell me, and continue.
4. Show real errors. Never fake results, hardcode agent answers or swap in mock memory.
5. If any problem occurs, find a solution and keep going: read the real error, check the official docs and try a fix. If you need a decision, a key, access or anything else, ask me right away. Give your suggested option and why, and ask for my suggestion. Do not drop or shrink a feature without asking me.
6. Never print or commit API keys. I will put them in `.env` myself.

## Before building: check the system and keys
1. Check the operating system, Python 3.11+, pip, Git, GitHub access and internet. Install what is missing, or give me exact steps.
2. Ask me for anything you need: Groq API key, Hindsight API key, GitHub repo, Render account. Tell me where to get each one and where to put it in `.env`. Never ask me to paste a key into the chat.
3. Test each one with a real call (Groq reply; Hindsight retain then recall; Git push) and show me a PASS or FAIL table. If something fails, show the error, fix it or tell me exactly what to do, then test again.
4. Do not start step 1 until Groq and Hindsight pass. Test again if either fails later.

**If something is unavailable:** first try to install or get it. If that is not possible, find a working alternative, tell me what changes and why, and ask before switching. Allowed examples: open-source Hindsight if Hindsight Cloud fails, another Groq model if the chosen one is unavailable, another free host if Render fails. Never replace Hindsight with other memory. Band Desktop is required: if it will not work, tell me at once so I can ask the organisers, and continue the other work meanwhile.

## Band AI (required by the hackathon)
We must use the Band Desktop app. Before step 1, guide me click by click to install it (https://www.band.ai, docs: https://docs.band.ai/band-desktop) and put two agents in one room:
- **Builder:** writes the code.
- **Reviewer:** tests each step, looks for bugs and edge cases, and checks it against this file. It does not rewrite the builder's code.

For each step: builder finishes, hands over to the reviewer in the room, fixes what is found, then both report to me. Check the current Band docs for how to add and message agents; do not guess commands. If my agent is not supported or only one can be connected, tell me and suggest a solution. Band is for building; do not add Band code to the app.

## Official judging
Innovation 30%, Hindsight memory 25%, technical implementation 20%, user experience 15%, real-world impact 10%.
- One persona (hotel receptionist) and one workflow (shift handover). Guest history and room suggestion are parts of that workflow.
- Memory must be central and visible, and the agent must clearly improve over time.
- Code must be clean, documented and handle edge cases.
- The value must be obvious within 60 seconds.

## 1. Problem and solution
Hotel complaints, promises and guest preferences get lost between shifts. Staff repeat fixes that did not last and give guests rooms with known faults.

ShiftMemory is an agent that remembers them, briefs the next shift, learns which fixes last and suggests the right room, with evidence.

Loop: **log -> brief -> check the fix -> learn -> warn and recommend**

Hindsight memory is mandatory and must be central and visible.

## 2. Stack (keep exactly this)
- One FastAPI app (Python 3.11+) that serves both the API and the UI
- UI: one `index.html` with plain JavaScript and CSS. No React, no build step
- SQLite, Pydantic
- Groq, model `openai/gpt-oss-120b`
- Hindsight Cloud, `hindsight-client`
- Deploy to Render (free web service) from GitHub

`.env`: `GROQ_API_KEY`, `GROQ_MODEL`, `HINDSIGHT_API_KEY`, `HINDSIGHT_BASE_URL=https://api.hindsight.vectorize.io`, `BANK_ID`

Read https://hindsight.vectorize.io/sdks/python first and use the current API:

```python
client = Hindsight(base_url=..., api_key=...)
client.retain(bank_id=BANK_ID, content="...", timestamp=when)
client.recall(bank_id=BANK_ID, query="...").results
client.reflect(bank_id=BANK_ID, query="...")
```

Use plain `def` endpoints, not `async def`, with this synchronous client.

## 3. Memory design
- **SQLite** holds exact facts: rooms, guests, tasks, attempts, deadlines, fault counts.
- **Hindsight** holds experience: what happened, what was tried, whether it lasted, staff notes, guest likes.
- `retain` after every complaint, attempt, outcome and note, as a full sentence with room, guest ID, action, result, staff name and date.
- `recall` before any advice, by room + issue and by guest ID. Show the recalled memories in the UI.
- `reflect` for "why" and pattern questions.

## 4. Features (only these)
1. **Log complaint** in plain words. The LLM returns JSON with room, guest, category, description, promise and deadline. If the room or issue is missing, ask.
2. **Briefing:** overdue first, then due soon, open, awaiting check, and repeat faults.
3. **Fix and outcome:** record the action, its type (repair, workaround, service) and result.
4. **Advice with evidence:** past attempts with date, action and result.
5. **Guest history and staff notes:** search by name or phone, show past complaints, preferences and needs, add a note.
6. **Room suggestion** for a guest or a typed request: top 3 with reasons, and why others were rejected.
7. **Ask box** with 6 quick-question buttons.
8. **Memory ON/OFF switch.**
9. **Reset demo** button that reloads SQLite sample data.

Not included: login, billing, check-in or check-out, React, voice, delete or merge functions.

## 5. Rules (enforce in code, the LLM only explains)
- Repeat fault: same room and category within 30 days, with 2 or more attempts that failed or did not last, or 3 or more complaints. Count only what happened after the last repair that worked and lasted, so a properly fixed fault (room 207) is not flagged.
- A workaround never clears a room fault.
- A repair did not last if the same room and category gets a new complaint after it, within 30 days. It then counts as failed.
- Clear a warning only when a repair is confirmed and the fault has not returned.
- Conflicting notes: show both and ask staff to check.
- Room suggestion: vacant rooms only; wheelchair means accessible only; exclude repeat faults; rank unresolved faults lower; then preference match; tie goes to the lower room number.
- No history: say so. Never invent events.
- **Memory OFF:** no recall, no reflect, no history. Use only the typed text, room descriptions and room status.

## 6. API
`POST /complaint`, `POST /outcome`, `POST /note`, `GET /briefing`, `GET /guests?q=`, `GET /rooms`, `POST /recommend-room`, `POST /ask`, `POST /reset`. Each takes `memory_on` where it matters.

## 7. UI
One page: header with staff name, shift and Memory switch; complaint box; briefing cards; guest search; room suggestion box; grid of 20 rooms; ask box; "Why this advice?" panel. Readable on a projector, with loading and error messages.

## 8. Safety
- Ask Groq for JSON (`response_format={"type": "json_object"}`) and validate it with Pydantic. On a function-calling or JSON error (such as `tool_use_failed`), retry once, then show a simple form so staff can still save the complaint.
- Keep code in small files (API, memory, LLM, database, rules) with short docstrings, and add a few tests for the section 5 rules.
- If Groq or Hindsight fails, save to SQLite first and show a short message.
- Never send phone numbers to Groq or Hindsight. Use guest IDs and replace guest names with IDs before retain.
- The live link is public: limit requests per minute so my credits are not drained.

## 9. Sample data
All fictional. `python seed.py` loads SQLite; `python seed.py --memory` also loads Hindsight using `retain_batch`. On startup, if SQLite is empty, load SQLite only, so restarts never duplicate memories. Dates and deadlines are relative to the current time. Reset demo does not clear Hindsight, so before the final demo use a new `BANK_ID` (locally and on Render) and run `python seed.py --memory`. Put these steps in the README and remind me.

### Rooms
| Room | Floor | Type / bed | View | Near lift | Noise | Status | Description |
|---|---|---|---|---|---|---|---|
| 201 | 2 | Standard / queen | Street | no | medium | vacant | Wheelchair accessible, walk-in shower |
| 202 | 2 | Standard / twin | Garden | no | low | occupied | Calm corner room |
| 203 | 2 | Standard / queen | Courtyard | no | low | vacant | Work desk, far from Wi-Fi router |
| 204 | 2 | Deluxe / king | City | no | medium | vacant | Large room, older AC unit |
| 205 | 2 | Standard / queen | Corridor side | no | medium | occupied | Close to the stairs |
| 206 | 2 | Deluxe / king | Garden | no | low | vacant | Bathtub |
| 207 | 2 | Standard / twin | City | no | medium | occupied | Extra storage |
| 208 | 2 | Standard / queen | Courtyard | no | low | vacant | Compact room |
| 209 | 2 | Deluxe / king | Street | yes | high | vacant | Next to the lift |
| 210 | 2 | Suite / king | City | yes | medium | occupied | Sitting area and iron |
| 301 | 3 | Standard / queen | Garden | yes | medium | vacant | Wheelchair accessible, grab rails |
| 302 | 3 | Deluxe / king | Garden | no | low | occupied | Balcony |
| 303 | 3 | Standard / twin | City | no | medium | occupied | Family friendly |
| 304 | 3 | Deluxe / king | Hill | no | low | occupied | Balcony and work desk |
| 305 | 3 | Standard / queen | Street | no | medium | vacant | Bright, faces the road |
| 306 | 3 | Suite / king | Hill | yes | medium | occupied | Sitting area |
| 307 | 3 | Deluxe / king | Garden | no | low | vacant | Back corner, above the pump area |
| 308 | 3 | Standard / queen | Garden | no | low | vacant | Quiet end of the corridor |
| 309 | 3 | Standard / twin | City | yes | high | vacant | Beside the lift |
| 310 | 3 | Deluxe / king | City | yes | medium | vacant | Coffee machine |

### Past complaints
| Days ago | Room | Guest | Category | Complaint | Action | Type | Result |
|---|---|---|---|---|---|---|---|
| 30 | 204 | Ms. Iyer | ac | AC not cooling | Reset AC | repair | worked, did not last |
| 29 | 203 | Mr. Khan | wifi | Wi-Fi keeps disconnecting | Restarted router | repair | worked, did not last |
| 28 | 207 | Ms. Das | water | No hot water | Reset geyser | repair | failed |
| 28 | 201 | Mr. Paul | cleaning | Towels not replaced | Sent towels | service | worked |
| 27 | 209 | Mr. Rao | noise | Loud lift noise at night | Gave earplugs | workaround | failed |
| 27 | 209 | Mr. Rao | noise | Still cannot sleep | Moved to room 202 | workaround | worked |
| 26 | 205 | Ms. Sen | other | TV remote not working | Changed batteries | repair | worked |
| 25 | 207 | Mr. Ali | water | Hot water stops quickly | Replaced tap | repair | failed |
| 24 | 206 | Ms. Nair | ac | AC rattling | Cleaned filter | repair | worked |
| 23 | 204 | Mr. Gupta | ac | Room warm, AC weak | Reset AC | repair | failed |
| 22 | 210 | Ms. Roy | cleaning | Bathroom not cleaned | Cleaned it | service | worked |
| 21 | 203 | Ms. Joseph | wifi | No internet on video call | Restarted router | repair | failed |
| 20 | 207 | Ms. Das | water | No hot water again | Plumber repaired pipe joint | repair | worked |
| 19 | 202 | Mr. Shah | other | Key card not working | Issued new card | repair | worked |
| 18 | 208 | Ms. Pillai | cleaning | Bedsheet stained | Changed bedsheet | service | worked |
| 17 | 201 | Mr. Verma | water | Low shower pressure | Cleaned shower head | repair | worked |
| 16 | 204 | Ms. Fernandes | ac | AC stopped at night | Reset AC | repair | failed |
| 15 | 205 | Mr. Bose | noise | Noise from corridor | Spoke to nearby guests | service | worked |
| 14 | 203 | Mr. Reddy | wifi | Wi-Fi very slow | Restarted router | repair | failed |
| 13 | 210 | Mr. Thomas | other | Safe locker stuck | Reset locker code | repair | worked |
| 12 | 307 | Ms. Kaur | noise | Water pump noise at night | Gave earplugs | workaround | failed |
| 12 | 206 | Ms. Kapoor | cleaning | Dustbin not emptied | Emptied it | service | worked |
| 11 | 202 | Ms. Mehta | water | Washbasin drain blocked | Cleared drain | repair | worked |
| 11 | 305 | Mr. Dsouza | water | Shower leaking | Replaced washer | repair | worked |
| 10 | 208 | Mr. Singh | other | Bedside lamp not working | Replaced bulb | repair | worked |
| 10 | 303 | Ms. Bansal | wifi | Weak signal | Moved the access point | repair | worked |
| 9 | 204 | Mr. Nair | ac | AC not cooling again | Gave a table fan | workaround | failed |
| 8 | 203 | Ms. Dutta | wifi | Laptop cannot connect | Gave hotspot | workaround | worked |
| 7 | 201 | Ms. Bhat | noise | Noise from street | Closed window seals | repair | failed |
| 6 | 205 | Mr. Jain | water | Flush not working | Fixed flush valve | repair | worked |
| 6 | 310 | Ms. Arora | cleaning | Coffee cups not replaced | Sent cups | service | worked |
| 5 | 210 | Ms. George | cleaning | Room not cleaned by 2 pm | Cleaned after follow-up | service | worked |
| 4 | 307 | Mr. Sethi | noise | Pump noise, could not sleep | Asked to close window | workaround | failed |
| 4 | 206 | Mr. Das | other | Kettle not working | Replaced kettle | repair | worked |
| 3 | 202 | Mr. Kumar | cleaning | No water bottles | Sent bottles | service | worked |
| 3 | 302 | Mr. Iqbal | ac | AC remote missing | Gave new remote | service | worked |
| 2 | 208 | Ms. Rani | water | Geyser not heating | One note says fixed, a later note says still cold | repair | conflicting |
| 1 | 203 | Mr. Ghosh | wifi | Wi-Fi down again | Restarted router | repair | failed |

"worked, did not last" means the attempt first worked and the fault later returned.

### Guests
Create a record for every name above and below, each with a unique fake phone such as 90000 00001. Add:
| Guest | Preferences | Special needs | Staff note |
|---|---|---|---|
| Mr. Rao | quiet, high floor, away from lift | none | "Light sleeper. Was happy after moving away from the lift." |
| Mr. Gupta | garden view | wheelchair | "Likes an extra water bottle." |
| Ms. Das | hot water early morning | none | "Bathes at 6 am, check geyser the night before." |
| Ms. Nair | cool room | extra pillow | "Dislikes strong room fragrance." |

### Open items
| Room | Guest | Task | Deadline |
|---|---|---|---|
| 205 | Ms. Menon | Extra pillow | 1 hour ago |
| 210 | Mr. Sinha | Iron not delivered | in 45 minutes |
| 202 | Ms. Paul | TV has no signal | in 4 hours |
| 207 | Mr. Joshi | Extra blanket | in 2 hours |
| not assigned | Mr. Rao | Arriving today, assign a quiet room | at check-in |

Do not pre-load an open AC complaint for room 204. It is logged live.

### Expected results (tests, do not hardcode)
- Room 204: resets don't last, call a technician
- Room 203: router restarts don't last
- Room 207: pipe repair fixed hot water, no warning
- Room 208: conflicting notes, check it
- Room 307: repeat noise fault, although its description looks quiet
- "Quiet room, high floor, away from lift": Memory OFF suggests 307; Memory ON suggests 308 and explains why not 307
- Wheelchair guest: suggest 301 above 201


## 10. Steps
1. Band room set up. Skeleton, `.env.example`, `.gitignore`, a script proving retain and recall work, and a deployed "hello" page on Render. Give me exact click-by-click deploy steps.
2. Database, seed data in both stores, log complaint, briefing, outcome. Basic UI for these.
3. Recall, evidence, repeat faults, memory switch, guest history, notes, room suggestion, ask box.
4. Check the expected results in section 9 and both demos, fix bugs, redeploy. Write the README: setup, architecture diagram, a clear "How Hindsight is used" section (retain, recall, reflect, with real examples), and "How we used Band". Push everything to GitHub and check that no keys are in it.

**Your job ends here:** a working, deployed, tested and documented app. Do not write the article, social post, video script or demo script. We will do those.

## 11. Demo that must work

### A. Main story (about 60 seconds)
1. "A morning receptionist promises a fix, then goes home." Log "Room 204 AC not cooling, promised a fix in 2 hours."
2. As the evening receptionist, ask "What is pending?"
3. The agent warns that resets did not last and shows evidence.
4. Ask for a quiet high-floor room away from the lift: Memory OFF gives 307, Memory ON gives 308 and explains why.

### B. Live learning curve (room 304 has no history)
1. Log "304 AC dripping water." The agent says it has no history and gives general advice.
2. Record "Drained the tray" as a repair that failed. Log the same complaint again: the agent advises against only draining.
3. Record "Technician cleared the drain pipe" as a repair that worked. Then ask in the Ask box, "304 AC is dripping again, what should we do?" (do not log a new complaint): the agent recommends that fix, citing both past attempts.

Test how long a new memory takes to become recallable, and show a "saving to memory" state until it is. This must work from real Hindsight memory, with nothing hardcoded.


