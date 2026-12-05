# Test Results

## 2026-11-19 — session 1, catalogue suggestions (M5.1)
- Backend: **125 passed** (`tests/test_suggestions.py` adds 11: category rules incl. existing categories and never
  overwriting, synonym tags exclude colours/existing words, description drafts from facts only, faithfulness guard
  (new number / new colour rejected), generate -> accept / accept edited / dismiss (only descriptive fields; dismissed
  not regenerated; decided -> 409; product status untouched), conflict when the field was filled meanwhile, validation
  + workspace isolation, **customer-request loop** ("trousers" unmatched twice -> suggestion with counts -> accept ->
  the AI now answers with the jeans and no handover), LLM rewrite accepted / rejected / failing.)
- Migration `9d998c1bb8c7`: upgrade -> downgrade -> upgrade OK; no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Smoke: **53/53** (adds 3: unmatched "trousers" via proxy, suggestion from that request, AI answers after accepting:
  "Yes! We have Black Skinny Jeans for KSh 1,500 ..."). Summary/week counts in the smoke script updated accordingly.
- Not tested: the Suggestions panel in a browser; the Gemini rewrite against the real API (no key).

## 2026-11-19 — session 1, WhatsApp templates (M3.2)
- Backend: **114 passed** (`tests/test_wa_templates.py` adds 10: analysis (positional ordering, named params with
  examples, unsupported reasons incl. variable URL button and authentication), sync with pagination + removal of deleted
  templates + sendable flags, sync rules (needs WABA id, digits only, admin-only, mock channel 422), positional template
  sent outside the 24 h window with exact Graph payload and rendered inbox text, named template with header params,
  validation (missing/blank/unknown params, pending, unsupported, other workspace 404, non-WhatsApp 422) with nothing
  sent, Graph failure recorded + rate limit 429, business-initiated start (opt-in required, E.164, contact/conversation
  reuse, reply lands in same conversation), status webhook pauses template + notification, reply-window flags).
- Migration `c3a5eb3cfc0f`: upgrade -> downgrade -> upgrade OK; no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Cross-process `scripts/whatsapp_e2e.py`: **12/12** (adds template sync, template send, business-initiated template).
- Regular smoke (WhatsApp off): **50/50**.
- Note: full-suite wall time on this machine was 6 min this run (it varies 1-6 min); the template file alone takes ~60 s.
- Not tested: real Meta templates (none approved/available), the template UI in a browser.

## 2026-11-19 — session 1, WhatsApp adapter (M3.1)
- Backend: **104 passed** (`tests/test_whatsapp.py` adds 15, all Graph calls to a mock transport: off by default (404/409,
  simulated fallback, no secrets exposed), verify handshake, connect rules (allow-list, bad id, Meta lookup failure,
  number claimed once globally, member 403), inbound text -> grounded AI reply sent to `+254...`, bad/missing/wrong-secret
  signatures rejected with nothing stored, retry dedupe + conversation reuse, status progression incl. out-of-order and
  failure notification, image -> human, business-scoped user id -> `recipient`, unknown number ignored, disconnected
  channel stores without replying, malformed payloads harmless / invalid JSON 400, team reply delivered, private notes
  never sent, 24 h window refused locally, API error 131047 recorded, simulator refuses real channel).
- Migration `4376020f27de`: upgrade -> downgrade -> upgrade OK (incl. partial unique index); no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- **Cross-process** `scripts/whatsapp_e2e.py` (backend started with test-only env vars + local fake Graph API on :8765):
  9/9 passed - handshake, connect with lookup, signed webhook, AI reply received by the fake Graph API at
  `/v27.0/{id}/messages` with the right token and recipient ("Yes! We have Red Dress in size M for KSh 2,200..."),
  retry deduped, inbox, team reply, read receipt, unsigned rejected.
- Regular smoke (normal settings, WhatsApp off): **50/50**; webhook returns 404 when off.
- Not tested: real Meta traffic (no credentials / public URL), the Channels and inbox UI changes in a browser.

## 2026-11-19 — session 1, business settings (M4.3)
- Backend: **89 passed** (`tests/test_settings.py` adds 5: defaults + partial updates, country/currency fixed, timezone
  validation on update and create, member 403 / admin ok / outsider 404, scheduler honours each toggle independently,
  re-enable catches up, live views unaffected).
- Migration `df6183e487bd`: upgrade -> downgrade -> upgrade OK; no drift. Existing workspace "cynret" has a valid
  timezone (Africa/Nairobi) and both reports on.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Smoke script: **50/50 checks passed** (adds 3: update settings via proxy, invalid timezone 422, settings route served).
- Note: full-suite wall time varied (80 s to 280 s) between runs on this machine; the slow steps were setup/teardown in
  older files and the same file runs in ~11 s alone, so it's environmental contention, not a regression.
- Not tested: Settings page in a real browser.

## 2026-11-19 — session 1, weekly report (M4.2)
- Backend: **84 passed** (`tests/test_summaries.py` now 13: adds week start, current-week live report with breakdown and
  highlights, weekly snapshot after the week ends + notification + idempotence + daily list unaffected, weekly grace
  period and 4-week backfill, previous-week comparison (+50%), week validation (non-Monday, future, bad input, bad
  period, outsider). `test_run_once` now uses a fixed clock so it can't flake on Mondays.)
- Migration `553aacb59f27`: upgrade -> downgrade -> upgrade OK (downgrade deletes weekly rows first); no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK. Bar colour validated with the dataviz palette validator
  (`#4b4fd8` on `#ffffff`, `#7b7ff0` on `#1b1e27`: all checks pass).
- Smoke script: **47/47 checks passed** (adds 2: this-week report via proxy, stored weekly list).
- Not tested: the bar strip/summary card rendered in a browser; a real Monday rollover.

## 2026-11-19 — session 1, daily summary (M4.1)
- Backend: **78 passed** (`tests/test_summaries.py` adds 7: timezone day bounds + invalid-timezone fallback, today-so-far
  numbers and highlights, empty day, scheduler snapshot + 7-day backfill from workspace creation + idempotence +
  notification, 5-minute grace after midnight, `run_once` across workspaces, isolation and input validation).
- Migration `0103669504c9`: upgrade -> downgrade -> upgrade OK; `alembic check` no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Smoke script: **45/45 checks passed** (adds 2: today-so-far summary via proxy with exact counts, stored list).
  Running server started the scheduler against the dev DB with no errors (0 snapshots: no finished day yet).
- Not tested: the scheduler crossing a real midnight; the summary card in a browser.

## 2026-11-19 — session 1, CSV import (M2.5)
- Backend: **71 passed** (`tests/test_csv_import.py` adds 13: grouping/prices/tags/images, aliases + semicolons + BOM +
  cp1252, row errors (missing name/price, bad price, negative stock, `javascript:` image URL) and warnings, file-level
  errors (empty, missing columns, junk, >2 MB), row/product limits, dry run writes nothing, drafts not used by the AI
  until approved, skip vs update (keeps approval and variant ids), row errors reported, workspace scoping).
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Smoke script: **43/43 checks passed** (adds 4: template CSV preview through the Vite proxy (1 new, existing product
  skipped), import, draft from CSV, AI answers about the product after approval).
- Not tested: the Import CSV dialog in a real browser; real spreadsheet exports.

## 2026-11-19 — session 1, live updates (M2.4)
- Backend: **58 passed** (`tests/test_live_events.py` adds 7: commit publishes dashboard + visitor hints with no content,
  private note not signalled to visitor, handover -> notification event, rollback publishes nothing, stream auth
  (401/404 incl. dashboard token misused as widget session), real streamed event on the dashboard stream and on the
  widget stream).
- Frontend: `tsc -b` 0 errors, `vite build` OK. Widget `frame.js`: `node --check` OK.
- Smoke script: **39/39 checks passed** against running servers (adds 5: both streams connect - dashboard stream
  *through the Vite proxy* - dashboard event for a visitor message in ~240 ms (includes AI reply generation),
  visitor hint for a team reply in ~50 ms, private note produces no visitor event).
- Not tested: live updates in a real browser.

## 2026-11-19 — session 1, team invitations (M2.3)
- Backend: **51 passed** (`tests/test_team.py` adds 8: invite -> preview -> accept, single use, email must match + auth
  required, invalid/revoked/expired tokens, token stored hashed, re-invite replaces pending, existing member 409,
  full role matrix (who can invite/change/remove/leave, admin vs member permissions), outsiders get 404,
  assignment incl. non-member rejected, explicit-null unassign, removal unassigns).
- Migration `58d7147afd0e`: upgrade -> downgrade -> upgrade OK; `alembic check` no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Smoke script: **34/34 checks passed** (adds 8: invitation link, `/invite/:token` route served, preview, invitee
  registers + accepts, members list, assign, teammate's "mine" view, member blocked from invitations).
- Not tested: Team/Invite pages in a real browser.

## 2026-11-19 — session 1, website widget (M2.1)
- Backend: **43 passed** (`tests/test_widget.py` adds 13: live channel + snippet, public config, visitor chat -> AI reply ->
  inbox, agent reply visible / private notes + activity hidden, incremental polling, session validation incl. cross-business
  and dashboard-token misuse, token rotation, disconnected channel, message + session rate limits, input validation,
  allowed origins -> `frame-ancestors` incl. rejecting `javascript:` origins, static assets + demo page, test channel protection).
- Migration `34284ce00441`: upgrade -> downgrade -> upgrade OK; `alembic check` no drift.
- Frontend: `tsc -b` 0 errors, `vite build` OK.
- Widget JS: `node --check` OK for `loader.js` and `frame.js`.
- Smoke script: **26/26 checks passed** (adds 9 widget checks: live channel, demo page, loader/frame/frame.js, CSP,
  config, visitor AI reply "Yes! We have Blue Straight Jeans for KSh 1,400...", inbox shows visitor, visitor polls team reply).
- Not tested: the widget UI in a real browser.

## 2026-11-19 — session 1 (Milestone 1)

### Backend unit/integration tests — `cd backend && .venv-win/Scripts/python -m pytest -q`
**30 passed** (29 for M1 + 1 login rate-limit test) (real PostgreSQL 18, isolated schema `astradesk_test`)

| File | Covers |
|---|---|
| `test_auth_workspaces.py` (9) | login rate limiting (429 after 10 failures, other accounts unaffected), health, register/login/me, case-insensitive duplicate email, weak password, 401s, workspace bootstrap (assistant + test channel), multiple workspaces, update/delete |
| `test_isolation.py` (2) | another user gets 404 on every workspace route and on foreign object ids; AI never uses another workspace's catalogue |
| `test_catalogue.py` (3) | product + variant CRUD, approve, filters, validation, mock import → drafts with missing fields |
| `test_ai_engine.py` (10) | in-stock answer with price, out-of-stock alternatives, other sizes, drafts never mentioned, handover keyword + notification, AI silent while human owns it, greeting, policy answer, missing policy → handover, auto-reply off, tone, catalogue overview |
| `test_inbox_insights.py` (3) | inbox views, private note vs takeover, hand back, resolve/reopen, disconnected channel 409 + notification, insights numbers |
| `test_providers.py` (3) | local default, faithfulness guard, Gemini failure falls back (no network) |

### Migrations
`alembic upgrade head` → `downgrade -1` → `upgrade head` on the dev DB: OK. `alembic check`: no drift between models and schema.

### Frontend
`npx tsc -b`: 0 errors. `npx vite build`: OK (198 kB JS / 63 kB gzip).

### End-to-end smoke — `backend/scripts/smoke_test.py` (through the Vite proxy at :5173)
All 17 checks passed: frontend serves, register, workspace, mock import + approve, assistant config, in-stock reply
("Yes! We have Black Skinny Jeans in size 28 for KSh 1,500…"), alternative recommendation, handover, inbox
needs-human view, agent reply, resolve, insights, cleanup.

### Not tested
Manual browser click-through of the UI; Gemini provider against the real API (no key, intentionally no calls).
