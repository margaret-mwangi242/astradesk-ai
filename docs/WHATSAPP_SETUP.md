# Connecting WhatsApp (Cloud API)

AstraDesk talks to Meta's official **WhatsApp Cloud API**. The integration is **off by default** and all credentials
live in environment variables (never in the database). Facts below were checked against Meta's docs on 2026-11-19;
re-check them if this guide is old.

## What you need
1. A Meta developer account and an app of type **Business** with the **WhatsApp** product added
   (developers.facebook.com → My Apps).
2. From **WhatsApp → API Setup**: the free **test phone number**'s *Phone number ID*, plus the recipient number(s) you
   add there (a test number only messages recipients you add; Meta's pages didn't state the exact limit when checked).
3. A **permanent access token** from a System User (Business Settings → System users), with
   `whatsapp_business_messaging` and `whatsapp_business_management` permissions (Meta recommends this for development).
   The temporary token shown on API Setup also works for a quick test but expires.
4. The app's **App Secret** (App settings → Basic).
5. A **public HTTPS URL** for the backend so Meta can deliver webhooks. Per Meta's docs, webhooks are not sent while
   the app is in Development mode, so the app must be switched to **Live**. *(Not done yet: public deployment needs
   your approval - see BLOCKERS.md.)* For local testing a tunnel such as Cloudflare Tunnel can expose port 8000.

## Server settings (`backend/.env`)
```
WHATSAPP_ENABLED=true
WHATSAPP_ACCESS_TOKEN=<system user token>
WHATSAPP_APP_SECRET=<app secret>
WHATSAPP_VERIFY_TOKEN=<any long random string you choose>
WHATSAPP_PHONE_NUMBER_IDS=<phone number id>[,<another id>]
WHATSAPP_GRAPH_VERSION=v27.0
PUBLIC_BASE_URL=https://<your public backend host>
```
Restart the backend. `GET /api/integrations` (signed in) shows whether WhatsApp is configured and the webhook URL.

## Register the webhook with Meta
WhatsApp → Configuration → Webhook: callback URL `https://<host>/api/webhooks/whatsapp`, verify token = your
`WHATSAPP_VERIFY_TOKEN`. Click **Verify and save**, then subscribe to the **messages** field.

## Connect a number to a business
Dashboard → Channels → Add channel → **WhatsApp Business** → enter the phone-number ID → **Connect WhatsApp**.
AstraDesk checks the ID with Meta before saving. Only IDs listed in `WHATSAPP_PHONE_NUMBER_IDS` can be connected,
and each number can belong to only one business.

## How it behaves
- Customer text messages get an automatic, catalogue-grounded reply (same assistant as the inbox and website chat).
- Images, audio, locations etc. are stored as "[image message - open WhatsApp to view]" and handed to a human.
- Team replies from the inbox are sent to WhatsApp; each outgoing message shows Sent / Delivered / Read or
  **Not delivered** with Meta's reason.
- WhatsApp only allows free-form replies within **24 hours** of the customer's last message. Outside that window
  AstraDesk refuses to send and says why (template messages are not supported yet).
- Webhooks must carry a valid `X-Hub-Signature-256`; retries (Meta retries for up to 7 days) are de-duplicated.
- If the channel is disconnected in AstraDesk, incoming messages are still stored and flagged for a human, without
  an automatic reply.

## Testing without Meta
`backend/scripts/whatsapp_e2e.py` runs a local fake Graph API and drives a backend started with test settings
(instructions at the top of the script). Unit tests: `tests/test_whatsapp.py`.

## Known limits
- One platform-level token: fine for your own numbers. Letting *other* businesses connect their own numbers
  self-service requires Meta **Embedded Signup** (Tech Provider), which would issue per-business tokens - not built.
- No template messages (needed to message customers after 24 h, or first).
- Media is not downloaded; no read-receipt sending ("blue ticks" for the customer).
