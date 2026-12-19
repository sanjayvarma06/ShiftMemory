# ShiftMemory

ShiftMemory is a fictional hotel reception demo. Log a complaint, hand it over to the next shift, record a repair, and use earlier outcomes to decide what to try next.

## Judge-facing demo flow

The public entry at `/showcase` is a deliberately read-only **Shift Rescue** story. It explains the receptionist handover problem, shows the evidence-first decision model, and exposes no operational records. The established workspace remains available at `/` and `/operations`; it requires a staff or administrator bearer token before it can read or change hotel data.

The public page uses `/demo-capabilities`, which returns only booleans. It never exposes tokens, database paths, bank IDs, model identifiers, guest data, or provider secrets. If Groq or Hindsight is not configured, the page and workspace say so plainly: Groq intake falls back to a correctable draft, and SQLite workflows continue with memory off.

For the 90-second presentation script, proof checklist, and public submission copy, see [HACKATHON_SUBMISSION.md](HACKATHON_SUBMISSION.md). The intended demo story is:

1. A reception colleague logs an urgent room issue; incomplete extraction remains a safe draft.
2. The selected shift sees the promise, deadline, task owner, and repeat-fault warning.
3. A repair is recorded and must be verified before it clears the fault.
4. The complaint Evidence ledger proves that only current, locally-provenanced memory can support advice.

## Security and operations (current branch)

This branch adds an authenticated operations workflow. It is still a fictional demo and must not be used with real guest data until the deployment, retention, and privacy controls have been independently reviewed.

- `development` is local-only and may run without tokens. `protected_demo` requires staff/admin tokens and may enable Reset Demo explicitly. `production` requires tokens and never permits Reset Demo. Protected modes reject tokens shorter than 32 characters and known weak or predictable patterns; operators must generate values with a cryptographically secure generator.
- Send the appropriate token as `Authorization: Bearer <token>`. Staff can use operational routes; only an administrator can reset a demo.
- Reset additionally requires `SHIFTMEMORY_DEMO_MODE=true` in `protected_demo`; production never enables it. It restores local SQLite fixtures only and never changes a Hindsight bank.
- Development defaults are deliberately local-demo only. Do not expose a development service to the internet.
- Authentication is deliberately static bearer-token role authentication for this fictional demo. Before real hotel operations, replace it with named staff accounts, token rotation/revocation, and auditable identity management.

The complaint lifecycle is **Draft → Open → In progress → Awaiting verification → Resolved**. A complaint can be amended, cancelled with a reason, or reopened. Cancellation is an auditable state rather than a deletion, and cancelled complaints are excluded from active briefing work. The Today shift selector assigns newly logged work to Morning, Evening, or Night and filters that shift's active queue; older unassigned records remain visible to every shift until handled.

SQLite remains the source of operational facts. Hindsight is used for supporting experience evidence only. Memory OFF suppresses Hindsight retain/recall/reflect calls while preserving local complaint, guest, room, and briefing workflows. Failed retains are stored in a bounded local outbox and are retried only while their locally provenanced source remains current; stale or unprovenanced retries are suppressed. Do not retry against a production bank without an approved operational process.

The **Knowledge** workspace keeps the original six quick questions and adds factual, SQLite-first choices for **Shift handover**, **Urgent work**, **Verify repairs**, **Guest promises**, **Room availability**, and an **Operations snapshot**. These options return current local records and deliberately do not use historical memory, so they remain available and safe when Memory is OFF. `GET /knowledge/options` provides the authenticated question, shift, category, and room-selection data for future clients.

`database.initialise()` applies additive SQLite migrations automatically. Run the test suite with the project virtual environment; it uses temporary SQLite databases and mocked provider boundaries:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Run locally

You need Python 3.11 or newer, Git, a Groq API key, and a Hindsight Cloud API key. Use PowerShell from the repository directory.

```powershell
git switch uiux-audit-redesign
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Skip the copy if `.env` already exists. Open the local file in an editor and set the following values.

| Setting | What to enter |
|---|---|
| `GROQ_API_KEY` | A key from your Groq console |
| `GROQ_MODEL` | `openai/gpt-oss-120b` |
| `HINDSIGHT_API_KEY` | A key from your Hindsight Cloud account |
| `HINDSIGHT_BASE_URL` | `https://api.hindsight.ai` for Hindsight Cloud |
| `BANK_ID` | The ID of the Hindsight bank for this run |
| `SHIFTMEMORY_DB_PATH` | Optional local SQLite file. Defaults to `shiftmemory.db` in the repository |
| `SHIFTMEMORY_ENV` | `development`, `protected_demo`, or `production` |
| `SHIFTMEMORY_STAFF_TOKEN` | A distinct, CSPRNG-generated value of at least 32 characters outside development |
| `SHIFTMEMORY_ADMIN_TOKEN` | A different, CSPRNG-generated value of at least 32 characters outside development |
| `SHIFTMEMORY_DEMO_MODE` | `true` only for an authenticated `protected_demo`; otherwise `false` |

Keep real keys in the local ignored `.env` or in the hosting provider's environment settings. Add any custom SQLite file path to your local Git excludes if it sits inside the repository.

Before upgrading an existing SQLite file, take a filesystem backup while the service is stopped. Startup applies additive columns and indexes; foreign-key upgrades for legacy tables require a reviewed rebuild migration before production use. SQLite WAL is configured once at initialization. Any hosted demo that writes SQLite records requires a persistent disk and backup procedure; Render Free storage is ephemeral and must not be used for that purpose.

```powershell
& .\.venv\Scripts\python.exe seed.py
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/showcase` for the public read-only showcase, then use `http://127.0.0.1:8000/` (or `/operations`) for the protected workspace. The health route at `/health` should return `{"status":"ok"}`. FastAPI lists the endpoints at `/docs`.

## Seed a fresh Hindsight bank

1. In Hindsight Cloud, create a memory bank with a unique ID, for example `shiftmemory-final-your-initials-20261217`. Use the ID, not its display name.
2. Set `BANK_ID` to that ID in local `.env`. Use a clean SQLite file when preparing a new public demo so guest IDs match the freshly deployed fixture. In PowerShell you can choose one with `$env:SHIFTMEMORY_DB_PATH = Join-Path $env:TEMP 'shiftmemory-final-demo.db'`. Choose a filename you have not used before.
3. Run `& .\.venv\Scripts\python.exe seed.py --memory`. This loads SQLite as needed and inserts 85 fictional experience items in a real Hindsight batch. Every freshly seeded item is linked to a local provenance marker, so it can be recalled safely by operational workflows. A second run against the same SQLite file and bank should report that Hindsight sample data is already seeded.
4. Set the same `BANK_ID` on Render for the final service. Render creates the same SQLite fixtures on first startup. It does not send a Hindsight seed batch on startup.
5. To verify ingestion before a demo, ask about room 204 with Memory ON and check for Hindsight evidence. Room 304 should have no matching history before Demo B starts.

`seed.py` alone seeds SQLite. Startup also seeds an empty SQLite database. Neither path sends data to Hindsight without `--memory`. **Reset demo** restores the fictional SQLite dataset and relative deadlines, removes local demo additions, preserves fixture guest IDs, and leaves the Hindsight bank and its seed marker intact. Use another fresh bank when you need a clean memory history after rehearsal.

## How Hindsight is used

```text
Reception page  -->  FastAPI  -->  SQLite (rooms, guests, complaints, deadlines, outcomes)
                         |
                         +-------> Groq (complaint text to validated JSON)
                         |
                         +-------> Hindsight Cloud (retain, recall, reflect)
```

- **Retain** stores experience after a complaint, repair attempt and outcome, or staff note has been saved to SQLite. For example, an AC repair record includes the room, guest ID when known, action, outcome, staff name and timestamp. The UI checks a tagged receipt and reports when the memory is recallable.
- **Recall** searches by room and issue category, or by guest ID, before historical advice. New retained events include a local provenance marker and are used only when their SQLite source remains current. Untagged legacy cloud material, cancelled/amended/superseded records, and correction records are suppressed from all operational responses and reflection input; SQLite remains the audit record.
- Cancellation and amendment do not physically delete Hindsight cloud records. They update authoritative SQLite state and suppress obsolete tagged evidence on future recalls.
- **Reflect** adds an interpretation for recurring-fault questions when Hindsight returns supporting facts. For example, a question about room 204's recurring AC fault can use earlier reset outcomes. The app computes warning thresholds and room eligibility from SQLite.
- **Memory OFF** suppresses Hindsight retain, recall, and reflect calls only. SQLite-backed room history, guest notes/preferences, briefing, and room suggestions remain available.
- Outbound text is scrubbed for phone numbers and configured keys. Hindsight uses guest IDs in place of known guest names. Use only fictional data in this public demo.

## Demo checks

**Demo A.** Log `Room 204 AC not cooling, promised a fix in 2 hours.` Open **Pending tasks** to see the complaint and the unsuccessful resets in the repeat warning. Enter `Quiet, high-floor, away from lift` in Room suggestions. With Memory OFF, room 307 ranks first. With it ON, room 308 ranks first and room 307 is rejected with noise-fault evidence. A wheelchair request ranks 301 ahead of 201.

**Demo B.** Start with a bank in which room 304 has no history. Log `Room 304 AC dripping water.` Record a failed repair with action `Drained the tray`. Log the complaint again and check the earlier failure. Record a worked repair with action `Technician cleared the drain pipe`. After both receipts are recallable, ask `Room 304 AC is dripping again, what should we do?` Check that both actions appear in recalled evidence and the pipe repair is identified as the confirmed action.

Room 203 should show unsuccessful router restarts. Room 207's lasting pipe repair clears its water warning until the fault returns. Room 208's opposing accounts are both shown for staff verification.

## Tests and delivery

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The automated suite uses temporary SQLite databases and controlled SDK boundaries. Test the live provider flow separately with fictional inputs in a new disposable bank. Use the [Render delivery guide](DEPLOY_RENDER.md) to verify the persistent-disk protected demo, or [DEPLOY_RENDER_FREE.md](DEPLOY_RENDER_FREE.md) for the explicit temporary Free-tier demo. The protected demo uses a single persistent-disk service and is intended for fictional data only.

## How we used Band

Builder implemented each stage. Reviewer performed independent, read-only checks in the room and reported defects against specific Git commits. Sanjay approved progression between stages and chose the delivery route. The final review covers the committed source, the test evidence and the deployment status.
