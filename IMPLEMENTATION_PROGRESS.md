# Implementation Progress

_Last updated: 2026-11-19 (session 1)_

## Status: Milestone 1 complete and verified; Milestone 2 started
A business owner can register, create one or more workspaces, build/approve a catalogue, configure the AI
assistant, run fictional customer conversations, and manage them in the unified inbox.

## What exists
### Backend (`backend/app`)
| Area | Files |
|---|---|
| Config / security | `core/config.py` (settings), `core/security.py` (Argon2, JWT), `core/ratelimit.py` (login limiter) |
| Models | `models/`: users, workspaces (+description), workspace_members, assistants (+tone, greeting, fallback, policies, auto-reply, handover keywords), products, product_variants, channels, contacts, conversations, messages, product_inquiries, notifications |
| Migration | `alembic/versions/d6596bc77ad5_catalogue_inbox_ai_assistant_tables.py` (on top of the original `c816a8133d38`) |
| Tenancy | `api/deps.py`: `CurrentUser`, `WorkspaceCtx`, `get_scoped`, role checks |
| Routes (`/api/...`) | `auth`, `workspaces`, `workspaces/{id}/products` (+`/approve`, `/mock-import`), `/assistant`, `/channels`, `/conversations` (+`/simulate`, `/{id}/simulate`, `/{id}/messages`), `/insights`, `/notifications` |
| AI | `services/ai/engine.py` (grounded planner), `services/ai/providers.py` (local default, optional Gemini) |
| Workflow | `services/conversations.py`: incoming message, AI reply, handover + notification, takeover, resolve |

### Frontend (`frontend/src`)
Login/register, business list + create, sidebar layout with unread-alert badge, Overview (insights), Inbox
(views, thread, reply/private note, take over/hand back, resolve/reopen, "send as customer", new test conversation),
Catalogue (filter, add/edit with variants, approve, delete, mock import), AI assistant settings, Channels (mock
channels, disconnect/reconnect).

## Milestone 2 progress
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
- No real channel integrations (all mock); see BLOCKERS.md.
- No website widget, team invitations, live updates (polling every 10-15s), mobile app, scheduled reports.
- The UI has been verified by typecheck, production build and the HTTP smoke test through the dev proxy, **not** by
  clicking through it in a browser in this session.
- Product matching is keyword-based (stemming, colour/size extraction); synonyms ("trousers" vs "jeans") are not handled; owners should add tags.
- Nothing is committed to git yet (repo has no commits).

## Exact next steps
1. M2.1 Website chat widget channel: `Channel.config["public_token"]`, public endpoint with per-IP rate limit, embeddable script.
2. Team invites + assignment to a specific member.
3. Replace polling with SSE.
4. Move the rate limiter to a shared store before running multiple workers.
