# AstraDesk AI

AI-powered customer service platform: unified inbox, owner-approved product catalogue, and catalogue-grounded AI replies.
See `DEVELOPMENT_PLAN.md`, `IMPLEMENTATION_PROGRESS.md`, `BLOCKERS.md`, `TEST_RESULTS.md`.

## Run locally (Windows)
PostgreSQL must be running (currently in WSL, reachable at 127.0.0.1:5432).

```powershell
# backend
cd backend
py -3.13 -m venv .venv-win            # first time
.venv-win\Scripts\pip install -r requirements.txt
copy .env.example .env                # first time; set DATABASE_URL and JWT_SECRET
.venv-win\Scripts\alembic upgrade head
.venv-win\Scripts\python -m uvicorn app.main:app --reload --port 8000 --timeout-graceful-shutdown 5

# frontend (second terminal)
cd frontend
npm install
npm run dev                           # http://localhost:5173
```

Background jobs: the API process also runs a scheduler that stores each business's daily summary after local
midnight. Disable with `SCHEDULER_ENABLED=false`.

## Tests
```powershell
cd backend
.venv-win\Scripts\python -m pytest -q                 # uses schema astradesk_test
.venv-win\Scripts\python scripts\smoke_test.py        # needs both servers running
cd ..\frontend; npm run build
```

## Try it
Register → create a business → Catalogue → "Import sample products (mock)" → approve them → Inbox →
"+ Test conversation" → ask "Do you have black jeans in size 28?".

Website chat: Channels -> Add channel -> "Website chat" -> "Open test page" opens a fictional store page with the
chat bubble. Paste the embed code on a real site once the backend is publicly reachable (set `PUBLIC_BASE_URL`).

WhatsApp is built but **off by default**; see `docs/WHATSAPP_SETUP.md` to connect a real number. Instagram/Facebook/TikTok/email channels are **simulated** until official API access is approved.
