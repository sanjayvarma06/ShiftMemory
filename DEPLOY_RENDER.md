# Deploy the final fictional demo to Render

The supplied Blueprint creates only `shiftmemory-demo-final`, an isolated protected-demo service from `uiux-audit-redesign`. It has auto-deploy disabled, a new one-gigabyte persistent disk at `/var/data`, and a database path under that disk. It cannot rename, overwrite, or attach to an existing ShiftMemory service. Do not point its `BANK_ID` at any existing Hindsight bank.

1. Create a **new disposable Hindsight bank** for this demo. Do not reuse a delivery, rehearsal, or production bank.
2. In the [Render Dashboard](https://dashboard.render.com), choose **New → Blueprint**, connect `sanjayvarma06/ShiftMemory`, select commit `7ff1d80a30a730076114376f8771cca60f549684` on `uiux-audit-redesign`, and use `render.yaml`.
3. Confirm the proposed service name is exactly `shiftmemory-demo-final`, plan is `starter`, and disk mount path is `/var/data`. Stop if the dashboard proposes an existing service.
4. Supply only this demo's `GROQ_API_KEY`, `HINDSIGHT_API_KEY`, and new disposable `BANK_ID` in the secret prompts. Render generates independent staff and admin tokens; never replace them with hardcoded values or print them.
5. After the first healthy deploy, use the service's Disk page to confirm the disk is attached. Before any schema change, download or copy a SQLite backup while the service is stopped. Render also maintains daily disk snapshots, but restoring one discards subsequent changes.
6. Smoke-test `/health` and authenticated read-only views first. Perform write workflows and Reset Demo only with fictional data and only on this protected-demo service. Never enable Reset Demo in production.

The disk makes this a single-instance demo service; it is not an HA database. It is deliberately paid because Render Free filesystems are ephemeral and cannot safely hold SQLite operational data. Hindsight retains cloud memories independently; cancelled or superseded memories are suppressed by SQLite provenance rules, not physically deleted.

An actual hotel deployment remains a separate, operator-reviewed production service: configure `SHIFTMEMORY_ENV=production`, set `SHIFTMEMORY_DEMO_MODE=false`, use distinct managed CSPRNG credentials, attach durable storage and backups, and keep verification read-only. See [Render's Blueprint reference](https://render.com/docs/blueprint-spec) and [persistent-disk documentation](https://render.com/docs/disks).
