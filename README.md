# Wrist Fracture Rehabilitation Research Application

**Research Title:** Fracture Recovery Progress Prediction Using Spatio-Temporal Graph Convolutional Network, Bidirectional Long Short-Term Memory, and Transformer  
**Academic Project:** BCD705 / SIH 2026 PS 26200  
**Anatomical Scope:** Wrist fractures and wrist functional rehabilitation  
**Status:** Phases 1–10 implemented (research prototype; clinical validation is not established)

## Clinical & Scientific Boundaries

- Movement measures **function**, not bone healing or fracture union.
- Never display "fracture healed", healing percentages, biological healing stages, or automatic return-to-activity clearance.
- X-ray classification does not establish exact fracture location (`localization_status="unavailable"` without reviewed localization annotations).
- Exercise plans require authenticated assigned clinician approval before activation.
- Future outcome forecasting is `unavailable` until longitudinal patient follow-up labels exist.

## Architecture & Change Notes

The reference project report described a single-process Streamlit prototype; this repository implements a separated **React + TypeScript + Vite + Tailwind CSS 3.4.17** frontend and **FastAPI + SQLAlchemy 2 + Alembic** backend (SQLite + local bounded executor by default for single-command development; PostgreSQL 16 + Redis 7 + Celery worker + unprivileged same-origin Nginx proxy in Docker Compose deployment). See [report-paper-change-notes.md](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/docs/report-paper-change-notes.md) for full parity notes with the original report/manuscript.

---

## First-Time Local Setup (Windows PowerShell)

Run all commands from the repository root (`c:\Users\LENOVO\OneDrive\Desktop\Fracture recovery` or your cloned folder) unless noted otherwise.

1. Verify system tools:
   ```powershell
   py --version
   node --version
   git --version
   ```
   *(If `py` fails on your machine, use `C:\Users\LENOVO\AppData\Local\Programs\Python\Python312\python.exe`.)*

2. Create and populate the project-local Python virtual environment:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r apps\api\requirements.lock.txt
   ```
   *(For ML extraction/training scripts under `ml/`, install [ml/requirements.txt](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/ml/requirements.txt) into `.venv`.)*

3. Install frontend dependencies and pinned browser MediaPipe tracking assets (WASM + SHA-256-verified `.task` models):
   ```powershell
   Push-Location apps\web
   npm.cmd ci
   npm.cmd run setup:mediapipe
   Pop-Location
   ```

4. Optional local `.env`: copy `.env.example` to `.env` if customizing ports, `APP_ENV`, or `DATABASE_URL` (`sqlite:///./fracture_rehab.db` by default).

5. Verify the environment:
   ```powershell
   .\scripts\check_env.ps1
   ```

## Local One-Command Development (SQLite)

Starts FastAPI (`http://127.0.0.1:8000`) and Vite (`http://127.0.0.1:5173`) without requiring Docker or Redis (`JOB_BACKEND=local`):

```powershell
.\scripts\dev.ps1
```

Run a non-interactive startup smoke check (migrates SQLite, boots both servers, verifies `/api/v1/health` and Vite HTTP `200`, and stops its child processes):

```powershell
.\scripts\dev.ps1 -Smoke
```

## Database Migrations & Account Provisioning

Apply Alembic migrations from `apps\api`:

```powershell
Push-Location apps\api
..\..\.venv\Scripts\python.exe -m alembic upgrade head
Pop-Location
```

Public registration (`/api/v1/auth/register`) creates **patient** accounts only. Provision administrator/clinician accounts and prune expired sessions using the CLI from `apps\api`:

```powershell
Push-Location apps\api
..\..\.venv\Scripts\python.exe -m app.cli create-admin --email admin@example.com --full-name "System Admin"
..\..\.venv\Scripts\python.exe -m app.cli create-clinician --email clinician@example.com --full-name "Dr. Wrist Specialist"
..\..\.venv\Scripts\python.exe -m app.cli list-users
..\..\.venv\Scripts\python.exe -m app.cli prune-expired-sessions --days 30
Pop-Location
```

---

## Production Docker Compose Deployment

1. Copy `.env.compose.example` to `.env` (never commit `.env`) and set a strong `POSTGRES_PASSWORD` plus explicit `CORS_ALLOWED_ORIGINS` (e.g. `https://rehab.example.com`).
2. Validate and launch all services (`postgres`, `redis`, `migrate`, `api`, `worker`, and `web` Nginx reverse proxy):
   ```powershell
   docker compose config -q
   docker compose up --build -d --wait
   ```
   - `api`, `worker`, and `web` run as non-root users (`10001` and `101`).
   - `postgres` (`5432`) and `redis` (`6379`) remain on the internal `backend` network only.
   - `web` serves the built SPA and proxies `/api/` same-origin on `127.0.0.1:8080`.
3. Provision initial accounts in the live container:
   ```powershell
   docker compose exec api python -m app.cli create-admin --email admin@example.com --full-name "System Admin"
   docker compose exec api python -m app.cli create-clinician --email clinician@example.com --full-name "Dr. Wrist Specialist"
   ```
4. Check readiness (`database`, writable `private_storage`, and `redis` broker):
   ```powershell
   curl.exe -fsS http://127.0.0.1:8080/api/v1/ready
   ```

### HTTPS & Camera Secure-Context Testing

Browser `getUserMedia` webcam tracking requires HTTPS outside `localhost` / `127.0.0.1`. Place a TLS edge reverse proxy in front of port `8080` using [tls.example.conf](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/infra/nginx/tls.example.conf) (`X-Forwarded-Proto: https`, `COOKIE_SECURE=true` default in `APP_ENV=production`). Keep `COOKIE_SECURE=false` **only** when verifying plain `http://127.0.0.1:8080` locally without TLS. See [deployment-operations.md](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/docs/deployment-operations.md).

### Backup, Restore & Retention / Deletion

```powershell
.\scripts\backup.ps1 -BackupDir .\work\backups\snapshot-1
.\scripts\restore.ps1 -BackupDir .\work\backups\snapshot-1 -ConfirmDestructive
docker compose exec -T api python -m app.cli verify-storage-consistency
```

- **Auth session token cleanup (`user_sessions` only — does not touch scans, sessions, landmarks, or backups):**
  ```powershell
  docker compose exec -T api python -m app.cli prune-expired-sessions --days 30
  ```
- **Authorized clinical record & file deletion:** Owning patient or administrator may call `DELETE /api/v1/sessions/{id}`, `DELETE /api/v1/scans/{id}`, or `DELETE /api/v1/cases/{id}` (or operator CLI `python -m app.cli delete-case --case-id <id>`).

---

## Running Full Tests & Checks

Run all Python/ML lint, `pip check`, `pip-audit`, pytest, and frontend Vitest/typecheck/ESLint/Prettier/build checks (pass `-IncludeDockerConfig` to also validate `compose.yaml`):

```powershell
.\scripts\test.ps1 -IncludeDockerConfig
```

Or run per-component checks directly:

- **Backend & ML lint, vulnerability audit + tests** (from repo root):
  ```powershell
  .\.venv\Scripts\python.exe -m pip check
  .\.venv\Scripts\python.exe -m pip_audit -r apps\api\requirements.lock.txt --progress-spinner off
  .\.venv\Scripts\python.exe -m ruff check apps\api ml
  .\.venv\Scripts\python.exe -m pytest apps\api\tests ml\tests -v
  ```
- **Frontend tests, typecheck, lint, format & build** (from `apps\web`):
  ```powershell
  Push-Location apps\web
  npm.cmd run test
  npm.cmd run typecheck
  npm.cmd run lint
  npm.cmd run format:check
  npm.cmd run build
  Pop-Location
  ```
- **ML report figures/tables generation**: `.\scripts\report-tables.ps1` (if added to your workflow) or run `.\.venv\Scripts\python.exe -m ml.src.audit_xray` / `.\.venv\Scripts\python.exe -m ml.src.train`.

## Visible local server terminals (2026-12-07)

From the project root, open two PowerShell terminals. Run `./scripts/start-backend.ps1` in the first and `./scripts/start-frontend.ps1` in the second. Keep both terminals open: API and Vite logs remain visible; Ctrl+C stops the server in that terminal. Backend: http://127.0.0.1:8000; frontend: http://127.0.0.1:5173. Run `./scripts/server-status.ps1` in another terminal to see listening addresses, ports, process IDs and executables. Existing port listeners are reported, never killed automatically. Do not run these alongside `dev.ps1` on the same ports.

Local backend uses `apps/api/fracture_rehab.db` (SQLite), with migrations applied before startup. No separate database server or Docker is required for this mode.

Progress now has a Show presentation demo toggle that fills the existing ROM/Pain chart, recorded-session table and review-flags section with three explicitly synthetic sessions and one illustrative flag. Demo accounts open in this view. Show my recorded data restores actual API records. Fixtures are never persisted, used for patient baselines, submitted for inference, or represented as clinician-reviewed. The separate Example ROM graph was removed.
