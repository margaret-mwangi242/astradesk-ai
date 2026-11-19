# Blockers

| # | Blocker | Impact | Needed to unblock | Workaround in place |
|---|---|---|---|---|
| 1 | No Meta developer app / app review (Instagram `instagram_manage_messages`, Messenger `pages_messaging`) | No real Instagram/Facebook messages | Meta Business account, app, review approval, public HTTPS webhook | Mock channels + simulator |
| 2 | No Meta developer app / WhatsApp credentials yet | Adapter is built and tested against a fake Graph API, but no real WhatsApp traffic | Meta Business app with WhatsApp, test phone-number ID, system-user token, app secret, public HTTPS URL (blocker 5), app in Live mode - steps in docs/WHATSAPP_SETUP.md. Self-service for other businesses additionally needs Embedded Signup (Tech Provider) | Feature flag off; simulated WhatsApp channels |
| 3 | TikTok messaging API eligibility/approval unknown | No TikTok | TikTok for Business developer approval | Mock channel |
| 4 | No Gemini API key configured | LLM rephrasing unavailable | Owner sets `AI_PROVIDER=gemini` + `GEMINI_API_KEY` (free tier, subject to limits) | Deterministic grounded engine (default) |
| 5 | No public deployment (by instruction) | Webhooks from platforms cannot reach the app | Permission + hosting decision | Local only |
| 6 | DB role `astradesk_user` has no CREATEDB | Can't create a separate test database | Optional: `CREATE DATABASE astradesk_test` as postgres | Tests use schema `astradesk_test` |
| 8 | No email provider (SMTP / transactional email service) configured | Invitations and future daily reports can't be emailed | Choose a provider + credentials (owner decision; may cost money) | Invitation link shown once in the dashboard for the owner to share |
| 7 | Windows `backend/.venv` is a broken WSL copy | Can't run with it on Windows | Recreate, or run from WSL | `backend/.venv-win` |
