# Implementation Progress

_Last updated: 2026-11-19 (session 1). Branch `feature/milestone-1-core`: M1 = `ed7d4b5`, widget = `97fb36e`, team = `dc6b639`, live = `d489f01`, CSV = `3a2e157`, daily summary = `f3403a8`, weekly = `acfea8b`, settings = `84e24d6`, WhatsApp = `496677f`, templates = `4dd56ef`; catalogue suggestions (M5.1) are uncommitted._

## Status: Milestone 1 complete and verified; Milestone 2 started
A business owner can register, create one or more workspaces, build/approve a catalogue, configure the AI
assistant, run fictional customer conversations, and manage them in the unified inbox.

## What exists
### Backend (`backend/app`)
| Area | Files |
|---|---|
| Config / security | `core/config.py` (settings), `core/security.py` (Argon2, JWT), `core/ratelimit.py` (login limiter) |
| Models | `models/`: users, workspaces (+description), workspace_members, assistants (+tone, greeting, fallback, policies, auto-reply, handover keywords), products, product_variants, channels, contacts, conversations, messages, product_inquiries, notifications |
| Migrations | `c816a8133d38` (original) -> `d6596bc77ad5` (catalogue/inbox/AI) -> `34284ce00441` (widget token) -> `58d7147afd0e` (invitations) -> `0103669504c9` (daily summaries) -> `553aacb59f27` (summary `period`, weekly) -> `df6183e487bd` (workspace report settings) -> `4376020f27de` (external ids, delivery status) -> `c3a5eb3cfc0f` (whatsapp_templates) -> `9d998c1bb8c7` (product_suggestions) |
| Tenancy | `api/deps.py`: `CurrentUser`, `WorkspaceCtx`, `get_scoped`, role checks |
| Routes (`/api/...`) | `auth`, `workspaces`, `workspaces/{id}/products` (+`/approve`, `/mock-import`), `/assistant`, `/channels`, `/conversations` (+`/simulate`, `/{id}/simulate`, `/{id}/messages`), `/insights`, `/notifications` |
| AI | `services/ai/engine.py` (grounded planner), `services/ai/providers.py` (local default, optional Gemini) |
| Workflow | `services/conversations.py`: incoming message, AI reply, handover + notification, takeover, resolve |

### Frontend (`frontend/src`)
Login/register, business list + create, sidebar layout with unread-alert badge, Overview (insights), Inbox
(views, thread, reply/private note, take over/hand back, resolve/reopen, "send as customer", new test conversation),
Catalogue (filter, add/edit with variants, approve, delete, mock import), AI assistant settings, Channels (mock
channels, disconnect/reconnect).

## Milestone 3 progress
- DONE (code) M3.1 WhatsApp Cloud API adapter - **off by default**, needs credentials to go live (BLOCKERS.md #2).
  Setup guide: `docs/WHATSAPP_SETUP.md`.
  - `services/whatsapp.py`: HMAC-SHA256 signature check over the raw body, payload parsing (text, button/interactive
    replies, other types; phone `wa_id` or new business-scoped user ids), Graph client (`send_text`,
    `lookup_phone_number`), 24 h service-window helper, injectable transport for tests. Graph version v27.0 (configurable).
  - `services/messaging.py`: inbound processing (dedupe by wamid via a unique partial index, contact by WhatsApp id,
    reuse latest conversation, AI reply for text, human handover for media or disconnected channels - messages are never
    dropped), `deliver()` for outgoing AI/team messages with `delivery_status`/`delivery_error`, status webhooks
    (sent < delivered < read, failed -> `delivery_failed` notification).
  - Routes: `GET/POST /api/webhooks/whatsapp` (verify handshake; signed events, always 200 once verified),
    `GET /api/integrations` (setup state, no secrets). Channel connect requires an allow-listed phone-number ID
    (`WHATSAPP_PHONE_NUMBER_IDS`), verified with Meta, unique across all businesses. Simulator refuses real WhatsApp channels.
  - Secrets only in env vars. Schema: `channels.external_id` (unique per type), `messages.external_id`,
    `delivery_status`, `delivery_error`.
  - Dashboard: "Connect WhatsApp" form when configured (else simulated), number shown on the channel, delivery
    ticks / "Not delivered: reason" on outgoing messages.
  - Not built: media download, Embedded Signup, sending read receipts.
- DONE (code) M3.2 WhatsApp template messages (`services/wa_templates.py`, `api/routes/wa_templates.py`):
  - Channel stores the WhatsApp Business Account ID (`config.waba_id`, set on connect or via PATCH `business_account_id`).
  - Admin sync from `GET /{WABA}/message_templates` (cursor pagination, max 20 pages); local copy replaced; each template
    analysed: supported subset = TEXT header (<=1 var), BODY, FOOTER, buttons without variables; positional `{{n}}`
    (sent in numeric order) or NAMED (`parameter_name`). Only APPROVED + supported templates are sendable.
  - `POST /conversations/{id}/template` (works outside the 24 h window), `POST /channels/{id}/whatsapp/start`
    (business-initiated; requires `opt_in_confirmed`, E.164 phone; reuses contact/conversation; team-owned).
    Rendered text stored as the outgoing message with `meta.template`; delivery status/failures as for other messages.
    60 template sends per workspace per hour (spend guard).
  - Webhook `message_template_status_update` updates status; APPROVED -> paused/disabled/etc. raises a notification.
  - `ConversationDetail.reply_window {applies, open, expires_at}` for real WhatsApp conversations.
  - Dashboard: reply-window bar + "Send template" modal (picker with variables and live preview, cost note); plain Send
    disabled when the window is closed (private notes still allowed); Channels WhatsApp panel with WABA ID, Sync,
    template table with "usable here" reasons, and "Message a customer first" with opt-in confirmation.
  - Pricing note (Meta, checked 2026-11-19): template messages charged per delivery; service replies free only up to
    1,000/number/month from 1 Oct 2026 - documented in docs/WHATSAPP_SETUP.md and shown in the UI.

## Milestone 5 progress
- DONE M5.1 Catalogue suggestions (`services/product_suggestions.py`, `api/routes/suggestions.py`, `models/suggestion.py`):
  - Owner-approved only; fields limited to category, tags (search words, added), description (only when empty).
    Price, stock, colours and sizes are never suggested.
  - Rules (offline, free): category from name words (prefers the workspace's existing categories); search-word tags
    from curated synonym groups + broader terms incl. common Swahili shopping words (suruali, gauni, viatu, mkoba);
    description drafts from the product's own name/category/colours/sizes.
  - Learning from customers: unmatched product requests from the last 90 days whose words are synonyms of a product's
    words become a "customer_requests" tag suggestion with counts (closes the "trousers vs jeans" gap).
  - Optional LLM rewrite of description drafts (`get_description_rewriter`, Gemini only if configured); rejected unless
    it adds no numbers/colours; failures fall back to the draft.
  - Regeneration replaces pending suggestions; dismissed ones are remembered; accept may be edited; 409 if the field
    was filled meanwhile or the suggestion was already decided. Router registered before products (path precedence).
  - Catalogue page: Suggestions panel (find, accept / edit / dismiss, tag chips removable, source labels).

## Milestone 4 progress
- DONE M4.1 Daily summary (`services/summaries.py`, `api/routes/summaries.py`, `models/summary.py`):
  - Per local day in the workspace timezone: new conversations, customer/AI/team messages, handovers, conversations
    handled fully by AI (+rate), avg first response, previous-day comparison, most-asked products, out-of-stock demand,
    unmatched requests, backlog waiting for a human; plain-language highlights generated deterministically (no LLM).
  - `GET /summaries/today` (live, partial), `GET /summaries/{YYYY-MM-DD}` (stored snapshot or computed), `GET /summaries`.
  - Background scheduler (FastAPI lifespan task, every `SCHEDULER_INTERVAL_SECONDS`=600): snapshots finished days
    (5-minute grace after local midnight, backfills up to 7 days, never before the workspace existed), unique per
    workspace+day, then an in-app `daily_summary` notification. `SCHEDULER_ENABLED=false` in tests.
  - Overview page: Daily summary card (Today so far, live via SSE + stored days).
  - Not done: email delivery (blocked, no provider), per-workspace opt-out.
- DONE M4.2 Weekly report:
  - Summary service generalised to periods (`compute_period(..., "day"|"week")`); weeks are Monday-Sunday local.
    Weekly adds `daily_breakdown`, `busiest_day`, "most asked-about product", comparison with the previous week.
    Numbers are computed over the whole week (not summed from daily snapshots).
  - Stored in the same table with a new `period` column (unique per workspace+period+start day); the scheduler
    snapshots the last finished week 5 min after Monday 00:00 local (backfill 4 weeks, not before the workspace's
    first week) and sends a `weekly_report` notification. `store_missing_summaries` returns `{"day": [...], "week": [...]}`.
  - API: `GET /summaries?period=week`, `GET /summaries/week/{monday|current}` (must be a Monday, <= 53 weeks back).
    The daily key `previous_day_new_conversations` was renamed `previous_period_new_conversations`.
  - Overview: Summary card with Daily/Weekly toggle and a per-day bar strip (single series, primary colour validated
    for contrast on both themes' card surfaces, hover/focus tooltip, screen-reader table).

- DONE M4.3 Per-business settings:
  - `workspaces.daily_summary_enabled` / `weekly_report_enabled` (default on). When off, the scheduler stores nothing and
    sends no alert for that period; re-enabling catches up within the normal backfill window. Live "so far" views stay on.
  - Timezone is validated against the IANA list on create and update (previously any string was accepted and silently
    treated as UTC). Country and currency are fixed after creation (ignored if sent).
  - Frontend Settings page: profile (name, description, timezone with suggestions), read-only country/currency, report
    toggles, owner-only "Delete business" confirmed by typing the name. Members see it read-only (API returns 403).
    Summary card notes when automatic saving is off; sidebar name refreshes after saving.

## Milestone 2 progress
- DONE M2.1 Website chat widget (first real, non-mock channel):
  - `POST /channels` with `type=website` creates a live channel with `public_token` (`wdg_...`), embed snippet and test-page URL.
  - Embed script `/widget/loader.js` adds a chat bubble and an iframe to `/widget/frame` (served by the backend, so
    API calls are same-origin; the host page can't read the chat). Chat UI: `app/widget/frame.html` + `frame.js`
    (vanilla JS, text inserted via `textContent` only).
  - Public API `/api/public/widget/{token}/config|sessions|messages`: visitor gets a signed `widget_session` JWT bound
    to one conversation + channel; agent replies reach the visitor by polling every 4 s; private notes/activity hidden.
  - Controls: 20 new chats/IP/hour, 20 msgs/chat/min, 60 msgs/IP/min, 2000-char messages, disconnected channel = 409,
    per-channel allowed websites -> CSP `frame-ancestors`, strict CSP on the frame, token rotation.
  - `/widget/demo?token=...` is a labelled fictional store page for testing.
  - Dashboard Channels page: embed code + copy, open test page, allowed websites, regenerate code.
  - Migration `34284ce00441` adds `channels.public_token` (unique).
- DONE M2.5 CSV catalogue import (`services/csv_import.py`, `POST /products/import?dry_run=&on_duplicate=skip|update`):
  - One row per variant, grouped by name; header aliases; comma/semicolon/tab; UTF-8 (BOM ok) with cp1252 fallback;
    prices like "KSh 1,500" / "12,50"; http(s)-only image URLs; limits 2 MB / 5,000 rows / 1,000 products / 200 variants.
  - Row errors skip that row and are reported with line numbers; warnings for conflicting prices and duplicate variants.
  - New products -> drafts (`source=csv_import`); duplicates by name (per workspace) are skipped or updated
    (update keeps approval status and variant ids matched on colour+size: a manual stock sync).
  - Dashboard: "Import CSV" dialog with client-side template download, preview (create/update/skip, errors, warnings),
    then confirm.
- DONE M2.4 Live updates (Server-Sent Events):
  - `core/events.py`: in-process `EventBus` + SQLAlchemy `after_flush`/`after_commit` hooks that turn new/changed
    Message, Conversation and Notification rows into *hint* events (ids/types only, no content), published only after
    commit, dropped on rollback. Keys `ws:{workspace}` (dashboard) and `conv:{conversation}` (visitor; public messages only).
  - `api/routes/events.py`: `GET /api/workspaces/{id}/events` (bearer auth, membership re-checked every 60 s) and
    `GET /api/public/widget/{token}/events` (`X-Widget-Session`). Auth uses a short-lived session from
    `get_session_factory` (no DB connection held while streaming). 15 s heartbeats, streams end after 5 min and clients
    reconnect, max 50 streams per key.
  - Dashboard: `src/live.ts` (fetch-stream reader, backoff reconnect, `resync` on (re)connect, debounced `useLiveEvent`);
    inbox list/thread, alerts badge and overview refresh on events; fallback polling slowed to 60 s; "Live" dot in sidebar.
  - Widget: `frame.js` opens the visitor stream and fetches messages on hints; fallback poll 30 s (was 4 s).
- DONE M2.3 Team invitations and assignment (`api/routes/team.py`, `models/invitation.py`):
  - Members list (any member), role change admin<->member (owner only; owner role fixed), remove (admin+ removes lower
    roles; anyone but the owner can leave; their conversations are unassigned).
  - Invitations: admin+, can only grant a role below your own; random token shown once as a link
    (`FRONTEND_BASE_URL/invite/{token}`), stored as SHA-256, 7-day expiry, single use, re-invite revokes the previous
    one, accept requires a signed-in user with the invited email. Unauthenticated preview endpoint.
  - No email is sent (no email provider configured); the owner copies the link. See BLOCKERS.md.
  - Assignment: `PATCH conversation {assignee_id}` (must be a member; `null` unassigns), activity message, "assignment"
    notification to the assignee, inbox view `mine`, assignee shown in list and thread.
  - Frontend: Team page, `/invite/:token` page (works signed in/out; safe `?next=` redirect after login/register,
    email prefilled), "Assigned to me" tab and assignee picker in the inbox.
- DONE M2.2 Login rate limiting: 10 failed attempts per IP+email per 15 min returns 429 (`core/ratelimit.py`; in-memory, single process only).

## Decisions worth knowing
- The Windows `backend/.venv` is a broken copy of a WSL venv (symlinks became 0-byte files). Development here uses
  `backend/.venv-win` (Python 3.13). The WSL copy at `~/projects/astradesk-ai` is **stale** (pre-session code).
- PostgreSQL runs in WSL and is reachable from Windows on `127.0.0.1:5432`.
- Tests use schema `astradesk_test` inside `astradesk_db` (role lacks CREATEDB); dev tables are not touched.
- Default AI provider is `local`: no network calls, no cost. Gemini is opt-in via env.
- Products without variants have "unverifiable" availability, so the AI states the price and hands over.
- Token stored in `localStorage` (simple; XSS-sensitive). Revisit with httpOnly cookies + CSRF.
- When editing these docs from Python on Windows, always pass `encoding="utf-8"`.

## Not done / known gaps
- Website chat is the only real channel; social channels are mock (see BLOCKERS.md).
- For real websites the backend must be publicly reachable over HTTPS (`PUBLIC_BASE_URL`); not deployed, by instruction.
- The widget's browser JS (`frame.js`, `loader.js`) passed `node --check` and its HTTP API is covered by tests and the
  smoke script, but it has not been exercised in a real browser this session.
- Live updates, like rate limits, are in-process: with several workers/instances, switch `EventBus.publish` to
  PostgreSQL `LISTEN/NOTIFY` (or Redis) so events reach streams held by other processes.
- The scheduler runs inside each API process; with several processes they race, but the unique constraint means only
  one snapshot per day is kept (the loser rolls back). Prefer one dedicated worker in production.
- Run uvicorn with `--timeout-graceful-shutdown 5` so open streams don't delay restarts.
- Rate limits are per process (in-memory) and use the direct client IP; behind a proxy run uvicorn with `--proxy-headers`.
- Invitation tokens travel in the URL path, so they can appear in server access logs and browser history; they are
  single-use and expire in 7 days. Consider POST-based token exchange if logs are shipped anywhere.
- No mobile app or emailed summaries/reports.
- The UI has been verified by typecheck, production build and the HTTP smoke test through the dev proxy, **not** by
  clicking through it in a browser in this session.
- Product matching is keyword-based (stemming, colour/size extraction); synonyms ("trousers" vs "jeans") are not handled; owners should add tags.

## Exact next steps
1. Open the widget test page in a browser and confirm the chat bubble, AI reply and team reply polling work.
2. Click through the Team page and an invite link in a browser (second browser profile for the invitee).
3. Open two dashboard tabs + the widget test page and watch messages appear live in a browser.
4. Try a real CSV export (e.g. from Excel/Google Sheets) through the Import CSV dialog in a browser.
5. After the first local midnight (and the first Monday), confirm the daily/weekly alerts appear for a real workspace.
6. Look at the weekly bar strip and the Settings page in a browser (light + dark) - not visually checked yet.
7. When Meta credentials + a public HTTPS URL exist: follow docs/WHATSAPP_SETUP.md and test with Meta's test number.
8. Remaining unblocked work: M6 mobile app, template media headers, more synonym data (per-workspace custom
   synonyms). Everything else is blocked (see BLOCKERS.md). Real template testing needs approved Meta templates.
9. Move rate limiters and the event bus to shared infrastructure before running multiple workers.
