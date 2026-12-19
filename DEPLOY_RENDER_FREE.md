# Deploy the free public demo to Render

Use `render-free.yaml` only to create the separate `shiftmemory-demo-free` service from the `uiux-audit-redesign` branch. This Blueprint is intentionally independent of the paid persistent-disk configuration in `render.yaml` and must never be connected to an existing service, production database, credential, or Hindsight bank.

The service uses Render's Free plan and deliberately stores SQLite at `/tmp/shiftmemory-demo-free.db`. The filesystem is ephemeral: the fictional SQLite fixture and all demo changes can disappear after a restart, sleep, redeploy, or instance replacement. This is a public demonstration only, never a durable hotel-operations deployment. The app recreates its fictional SQLite fixture when the database is empty.

1. In Render, create a **new Blueprint** from `sanjayvarma06/ShiftMemory`, branch `uiux-audit-redesign`, with Blueprint path `render-free.yaml`.
2. Confirm Render proposes exactly `shiftmemory-demo-free`, plan **Free**, no disk, and auto-deploy disabled. Stop if an existing service is selected.
3. Enter new, distinct 32+ character CSPRNG-generated `SHIFTMEMORY_STAFF_TOKEN` and `SHIFTMEMORY_ADMIN_TOKEN` values in Render's secure prompts. Do not reuse, print, commit, or share existing credentials.
4. This configuration intentionally omits Groq and Hindsight credentials. Natural-language complaint extraction saves a correctable local draft when Groq is unavailable. Use the UI's **Use Hindsight memory** control in the off position; SQLite-backed shifts, briefings, guests, rooms, tasks, complaints, and recommendations remain available. No cloud memory is read or written.
5. After deployment, check `/health`. The public `/showcase` route is read-only and discloses only non-secret provider capability flags. Open `/` or `/operations`, authenticate with the independently created staff token, and verify Reset Demo requires the independently created admin token. All demo work is fictional and disposable.

Do not seed Hindsight or add a `BANK_ID` to this free public demo unless an operator first creates a new disposable bank and explicitly accepts any provider cost or retention implications. Existing cloud banks must remain untouched.
