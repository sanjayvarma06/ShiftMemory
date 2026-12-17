# Deploy Stage 1 to Render

1. Sign in at [dashboard.render.com](https://dashboard.render.com), then choose **New +** > **Blueprint**.
2. If asked, connect GitHub. Select the `sanjayvarma06/ShiftMemory` repository and click **Connect**.
3. Keep the branch as `main` and the Blueprint Path as `render.yaml`.
4. Review the single web service, then click **Deploy Blueprint** (it may be called **Apply**).
5. Open the new service's **Environment** page. Add `GROQ_API_KEY` and `HINDSIGHT_API_KEY` from your local `.env`; do not paste them into GitHub or this file. Click **Save changes**.
6. Wait until the service status is **Live**, then open its public URL. Open `<your Render URL>/health`; it should show `{"status":"ok"}`. The base URL shows the ShiftMemory Stage 1 page.

The three non-secret settings (`GROQ_MODEL`, `HINDSIGHT_BASE_URL`, and `BANK_ID`) are already defined in `render.yaml`.
