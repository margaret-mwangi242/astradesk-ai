# AstraDesk AI — Development Plan

Product vision: an AI-powered customer-service management app (not just a chatbot) for small businesses:
one dashboard for customer messages, an owner-approved product catalogue, and AI that answers routine
questions from verified data and hands the rest to a human.

## Architecture
- **Backend**: Python / FastAPI, SQLAlchemy 2, PostgreSQL, Alembic (`backend/`)
- **Frontend**: React 18 + TypeScript + Vite web dashboard (`frontend/`), dev proxy `/api` → `127.0.0.1:8000`
- **Auth**: email + password (Argon2 via pwdlib), JWT bearer tokens
- **Tenancy**: every business = a `Workspace`; all data rows carry `workspace_id`; every workspace route goes through
  `get_workspace_context` (membership check, 404 for non-members) and `get_scoped` / workspace-filtered queries.
- **AI**: `services/ai/engine.py` plans replies *only* from approved products, variant stock and written policies.
  `providers.py` optionally rephrases with Gemini (off by default) with a numeric faithfulness guard.
- **Integrations**: channels are clearly labelled **mock** until official API approval exists.

## Reference research (clean-room, no code copied)
- Chatwoot (MIT core; `enterprise/` is NOT MIT — never copy from it): conversation as aggregate with statuses
  open/pending/resolved/snoozed; message type vs. sender type vs. private flag; channels = inboxes; activity messages.
- Gorgias: AI outcome/intent stored on the ticket for analytics; handover with context; product info shown inside the thread.

## Milestones (dependency order)
### M1 — Functional core (DONE, see IMPLEMENTATION_PROGRESS.md)
1. Auth (register/login/me) ✅
2. Workspaces, multiple per account, owner membership, isolation ✅
3. Product catalogue with variants/stock, draft → approve review, missing-field prompts, mock import ✅
4. AI assistant configuration (tone, greeting, handover message, policies, keywords, auto-reply toggle) ✅
5. Grounded AI replies: availability, price, out-of-stock alternatives, policies, greeting, handover ✅
6. Unified inbox: views, thread, agent reply, private notes, take over / hand back, resolve/reopen ✅
7. Conversation simulator (fictional customers) on test + mock channels ✅
8. Basic insights + in-app notifications (handover, channel disconnected) ✅

### M2 — Real customer entry point & team (NEXT)
1. DONE: website chat widget (iframe-based embed, public token, signed visitor sessions, rate limits, allowed sites).
2. DONE: login rate limiting (in-memory). Still to do: refresh tokens or shorter-lived tokens; shared-store limiter.
3. DONE: team invitations (link-based, hashed single-use tokens), roles, removal, assignment + "Assigned to me".
4. DONE: SSE live updates for dashboard and widget (in-process bus; LISTEN/NOTIFY needed for multi-worker).
5. DONE: CSV catalogue import with preview, drafts, skip/update of duplicates.

### M3 — Messaging integrations (blocked on approvals, see BLOCKERS.md)
WhatsApp Business Platform incl. template messages (DONE in code, off by default - see docs/WHATSAPP_SETUP.md) → Instagram/Messenger (Meta app review) → email (IMAP/SMTP) → TikTok.
Each needs: OAuth connect flow, webhook signature verification, outbound send, token refresh, disconnect alerts.
Evaluate Chatwoot as an alternative channel layer (self-host + its API/webhooks) before building each adapter.

### M4 — Insights & notifications
DONE: daily summary (in-app, scheduled snapshots + live "today so far"). DONE: weekly report (in-app); per-business report toggles + Settings page. TODO: email delivery (blocked), push notifications to mobile, unanswered-question → FAQ suggestions.

### M5 — Catalogue intelligence
DONE: owner-approved suggestions for category, search words (incl. learned from unmatched customer requests) and
description drafts (rules; optional guarded LLM rewrite). TODO: extract products from connected sources
(captions/images) into drafts; automatic price/stock sync.

### M6 — Mobile app
React Native / Expo app reusing the same API: inbox, take over, notifications.

### Later
Better retrieval (pg_trgm / embeddings), multilingual (Swahili) handling, voice calls.
