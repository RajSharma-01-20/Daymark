# Daymark — Personal Task Manager

Daymark is a standalone task manager with email/password accounts. Tasks, projects, and tags are scoped to the signed-in account. It does not use SSO.

## Live Deployment

- **Web App (Vercel)**: https://daymark-lilac-mu.vercel.app
- **API (Render)**: https://daymark-gb35.onrender.com (Health check: https://daymark-gb35.onrender.com/health)

## Features

- Inbox, Today, Tomorrow, Upcoming, All Tasks, and Completed views
- Quick-add and editable tasks with notes, priorities, start/due dates, checklists (subtasks), and recurring schedules (daily, weekly, monthly)
- Projects (create, rename, recolor, delete), tags (filtering & picker), search, completion tracking, and preferences
- Mobile-responsive UI with PWA support (installable on phone) and a mobile quick-add button
- Per-account storage with local SQLite or PostgreSQL
- Email delivery (HTML + plain text): daily reminders for overdue, due-today, due-soon, and high/urgent priority tasks, plus email verification, password reset, and login alerts

## Run locally (PowerShell)

From the project root, prepare the Python environment and local configuration:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r backend\requirements.lock
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
```

Start the API in one terminal:

```powershell
uvicorn main:app --app-dir backend --reload --port 8101 --env-file .env
```

In a second terminal:

```powershell
Set-Location frontend
npm install
npm run dev -- --port 5174
```

Open http://localhost:5174. SQLite is used by default for local data. Set `DAYMARK_DATABASE_URL` in `.env` to use PostgreSQL. The first account created in an existing single-user database inherits its old `local-user` tasks.

`backend/requirements.txt` declares allowed dependency ranges. `backend/requirements.lock` pins the resolved direct and transitive packages with hashes and platform markers for repeatable installs on Render and local development. To refresh the universal lock after changing those ranges, install `uv` and run:

```powershell
uv pip compile --universal --generate-hashes --python-version 3.14 --output-file backend\requirements.lock backend\requirements.txt
```

## Before deployment

- Use a persistent PostgreSQL database. The local SQLite file is for development and should not be used as ephemeral deployment storage.
- Set `DAYMARK_SESSION_SECRET` to a long random secret, set `COOKIE_SECURE=true`, and set `WEB_URL` to the exact HTTPS frontend origin.
- Keep the API and database private to the application, back up the database, and do not commit `.env` or database files.
- To send reminders and account emails, either set `DAYMARK_BREVO_API_KEY` (HTTPS API, recommended on Render free tier) + `DAYMARK_SMTP_FROM`, or configure `DAYMARK_SMTP_HOST`, `DAYMARK_SMTP_PORT` (usually `587` with STARTTLS), `DAYMARK_SMTP_USER`, `DAYMARK_SMTP_PASSWORD`, and `DAYMARK_SMTP_FROM`. Leave reminders off until email delivery is configured. The scheduler sends at most one daily email per account when there are overdue, due-today, due-soon, or high/urgent priority tasks.
- Run a single API process while using the built-in reminder scheduler; multiple API workers could send duplicate reminder emails.
- Set `VITE_DAYMARK_URL` in the frontend build environment to the deployed API origin. Configure CORS using the exact frontend origin in `WEB_URL`.
- You can deploy with the included [render.yaml](render.yaml) Blueprint (API + PostgreSQL + static frontend) or deploy the frontend to Vercel using [frontend/vercel.json](frontend/vercel.json).

