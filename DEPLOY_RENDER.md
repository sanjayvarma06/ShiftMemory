# Deploy the final demo to Render

Use a separate service for the reviewed release branch and leave existing services untouched throughout verification. Do not deploy this audit branch until security and storage decisions have been approved.

Before any production deployment, set `SHIFTMEMORY_ENV=production`, supply long random `SHIFTMEMORY_STAFF_TOKEN` and `SHIFTMEMORY_ADMIN_TOKEN` values through Render's secret environment settings, and leave `SHIFTMEMORY_DEMO_MODE=false`. A Render Free filesystem is not suitable for durable operational records.

The clean delivery bank for this handover is `shiftmemory-final-541eb403`. It is already seeded and has no room 304 rehearsal history. Create a separate fresh bank for a hosted verification run that starts with room 304 empty, using the steps in [README.md](README.md).

1. In the [Render Dashboard](https://dashboard.render.com), choose **New → Blueprint** and connect `sanjayvarma06/ShiftMemory`.
2. Choose the reviewed release commit from `uiux-audit-redesign`, leave the Blueprint path as `render.yaml` and confirm it proposes a separate service. If the name is already taken in your workspace, create an independent **Web Service** with its own name and the settings below.
3. Enter `BANK_ID`, `GROQ_API_KEY` and `HINDSIGHT_API_KEY` when prompted. Use the freshly seeded final demo bank from the delivery notes. Keep the keys in Render's Environment section.
4. Choose **Deploy Blueprint**. Check the service's **Events** for the approved commit and wait for **Live**. Confirm `SHIFTMEMORY_ENV=production`, distinct 16+ character staff/admin secrets, and `SHIFTMEMORY_DEMO_MODE=false` before exposing the URL.
5. Open the service URL and `/health`. Verify room 204's existing Hindsight evidence and both recommendation modes. Run the two demo workflows from the README on the new service with fictional data only.
6. Use a separate protected-demo service, fresh rehearsal bank, and disposable SQLite file for any workflow that writes room 304 outcomes. Do not enable Reset Demo or write rehearsal data on the production service. Before handover, deploy the reviewed production commit with its untouched bank and a fresh/persistent production database.

If creating the web service manually, use **Python 3**, the reviewed release branch, build command `pip install -r requirements.txt`, and start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Set the health check path to `/health`, turn automatic deploys off, and copy the environment variable names from [README.md](README.md).

The Free plan uses temporary disk storage. An instance replacement can erase local activity, and startup then recreates the SQLite fixture. Hindsight is a separate cloud store and keeps its bank. See [Render's FastAPI guide](https://render.com/docs/deploy-fastapi), [Blueprint reference](https://render.com/docs/blueprint-spec), and [Free plan limitations](https://render.com/docs/free).
