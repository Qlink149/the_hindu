# The Hindu Sales Intelligence

Web app for The Hindu calling campaigns. Backend is FastAPI; frontend is React.

## Calling engine: Vaanii AI

Vaanii is used whenever `VAANII_API_KEY` and `VAANII_CAMPAIGN_ID` are both set; otherwise the app falls back to Bolna.

1. Copy the campaign id from the Vaanii dashboard (Agents → Campaigns → Copy Campaign ID).
2. Set `VAANII_API_KEY`, `VAANII_CAMPAIGN_ID` and a random `VAANII_WEBHOOK_SECRET` (see `backend/env.example`).
3. On boot the API registers `https://<your-api-host>/api/webhooks/vaanii?token=<secret>` as the campaign webhook.
   The host comes from `PUBLIC_API_URL`, or `RENDER_EXTERNAL_URL` on Render.
4. A background job re-checks unfinished calls every 5 minutes, so a missed webhook still lands.

`VAANII_DIAL_MODE=immediate` dials each lead as soon as it is pushed. `auto` only enrolls leads and lets the
Vaanii campaign schedule the calls (better for very large uploads).

## Bolna webhook (legacy)

After the API is live, set the Bolna agent webhook to:

`https://<your-api-host>/api/webhooks/bolna`

Keep the API process always-on. A sleeping free host will drop background CSV jobs and inbound webhooks.
