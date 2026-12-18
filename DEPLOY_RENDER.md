# Deploy the final demo to Render

Use a separate service for the reviewed release branch and leave existing services untouched throughout verification. The supplied Blueprint is intentionally named `shiftmemory-audit-review`; it must never be connected to an established production service. Do not deploy this audit branch until security and storage decisions have been approved.

Before any production deployment, set `SHIFTMEMORY_ENV=production`, supply distinct CSPRNG-generated `SHIFTMEMORY_STAFF_TOKEN` and `SHIFTMEMORY_ADMIN_TOKEN` values of at least 32 characters through Render's secret environment settings, and leave `SHIFTMEMORY_DEMO_MODE=false`. A Render Free filesystem is not suitable for durable operational records.

The clean delivery bank for this handover is `shiftmemory-final-541eb403`. It is already seeded and has no room 304 rehearsal history. Create a separate fresh bank for a hosted verification run that starts with room 304 empty, using the steps in [README.md](README.md).

1. In the [Render Dashboard](https://dashboard.render.com), choose **New → Blueprint** and connect `sanjayvarma06/ShiftMemory`.
2. Choose the reviewed release commit from `uiux-audit-redesign`, leave the Blueprint path as `render.yaml`, and confirm it proposes the new `shiftmemory-audit-review` service. Do not point it at any existing service or production bank.
3. Give the review candidate only a separate rehearsal bank and non-production credentials. Keep keys in Render's Environment section.
4. Its only permitted smoke checks are read-only: `/health`, authenticated navigation, and read-only guest/room/briefing views against fictional data. Do not create complaints, outcomes, tasks, notes, or Hindsight memories there.
5. Run write-producing Demo A/B workflows only on a separate `protected_demo` service with a disposable SQLite database and fresh rehearsal bank. Never enable Reset Demo or perform rehearsal writes on production.
6. After independent approval, an operator must create a separately named production **Web Service** manually, set `SHIFTMEMORY_ENV=production`, use distinct CSPRNG-generated 32+ character staff/admin secrets, set `SHIFTMEMORY_DEMO_MODE=false`, and attach persistent storage plus an approved backup process. Production verification remains read-only.

For the manually created production Web Service, use **Python 3**, the independently approved commit, build command `pip install -r requirements.txt`, and start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Set the health check path to `/health`, turn automatic deploys off, and copy the environment variable names from [README.md](README.md). Do not use the review-candidate Blueprint name for production.

The Free plan uses temporary disk storage. An instance replacement can erase local activity, and startup then recreates the SQLite fixture. Hindsight is a separate cloud store and keeps its bank. See [Render's FastAPI guide](https://render.com/docs/deploy-fastapi), [Blueprint reference](https://render.com/docs/blueprint-spec), and [Free plan limitations](https://render.com/docs/free).
