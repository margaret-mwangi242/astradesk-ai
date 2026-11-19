# Test Results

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
All 18 checks passed: frontend serves, register, workspace, mock import + approve, assistant config, in-stock reply
("Yes! We have Black Skinny Jeans in size 28 for KSh 1,500…"), alternative recommendation, handover, inbox
needs-human view, agent reply, resolve, insights, cleanup.

### Not tested
Manual browser click-through of the UI; Gemini provider against the real API (no key, intentionally no calls).
