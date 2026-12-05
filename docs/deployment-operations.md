# Deployment, HTTPS, Camera Secure-Context & Operations Runbook

## 1. Required Deployment Configuration & Secrets Handling

Never commit `.env`, `.env.compose`, private keys, certificates, database dumps, or `private_storage` uploads to Git.

Copy `.env.compose.example` to `.env` (outside VCS) on the target host and populate:

| Variable | Purpose | Requirement / Rule |
| --- | --- | --- |
| `APP_ENV` | Application mode | Set `production` for deployed containers (`Secure` cookies enabled automatically). |
| `COOKIE_SECURE` | Cookie `Secure` attribute | Keep `true` (default in `production`) behind HTTPS. Set `false` **only** during local `http://localhost:8080` Compose testing without TLS. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | PostgreSQL credentials | Supply a strong non-default password; `compose.yaml` refuses empty passwords and does not expose port `5432` publicly. |
| `CORS_ALLOWED_ORIGINS` | Explicit HTTPS origin allowlist | Set exact origin(s), e.g. `https://rehab.example.com`. Wildcard `*` is rejected. |
| `WEB_BIND_HOST`, `WEB_PORT` | Reverse-proxy host binding | Bind `127.0.0.1:8080` behind an edge TLS proxy; keep `api`, `worker`, `postgres`, and `redis` on the internal `backend` network only. |
| `RETENTION_SESSION_DAYS` | Session pruning window | Controls `python -m app.cli prune-expired-sessions --days N`. |

Operator CLI account provisioning (`create-admin`, `create-clinician`) should be executed inside the running `api` container or with target `DATABASE_URL` configured, using interactive password prompts (`--password` omitted) in real environments so credentials do not appear in shell history or logs.

## 2. Same-Origin Reverse Proxy & HTTPS (Camera Secure Context)

Deployed and mobile web browsers block `navigator.mediaDevices.getUserMedia` (webcam tracking) on non-secure `http://` origins other than `http://localhost` / `http://127.0.0.1`.

1. **Local Development (`.\scripts\dev.ps1`):** Access `http://127.0.0.1:5173` or `http://localhost:5173` on desktop; desktop browsers treat localhost as a secure context for webcam testing.
2. **Local Docker Preview:** `infra/nginx/default.conf` serves the compiled React SPA and proxies `/api/` same-origin to `api:8000` on `http://127.0.0.1:8080` with `Permissions-Policy: camera=(self)`.
3. **Deployed / Mobile HTTPS Testing:** Terminate TLS 1.2/1.3 in front of port `8080` using a managed load balancer or edge Nginx server (see [tls.example.conf](file:///c:/Users/LENOVO/OneDrive/Desktop/Fracture%20recovery/infra/nginx/tls.example.conf)), forwarding `X-Forwarded-Proto: https` and setting `COOKIE_SECURE=true` and `CORS_ALLOWED_ORIGINS=https://<your-domain>`.
   - Verify on mobile/remote browsers over `https://<your-domain>` that camera permission prompts appear and `navigator.mediaDevices` is defined.
   - Verify denied-permission fallback by denying camera permission in browser site settings and checking that the Live Exercise tracker surfaces the permission-denied error without freezing or fabricating reps.

## 3. Health vs Readiness & Queue Outage Behavior

- `GET /api/v1/health` reports process liveness, SQL dialect connectivity, and model capability availability (`xray_analysis`, `movement_analysis`, `outcome_forecasting`).
- `GET /api/v1/ready` checks PostgreSQL (`SELECT 1`), writable `PRIVATE_STORAGE_DIR`, and Redis broker connectivity (`PING`) when `JOB_BACKEND=celery`. Returns HTTP `200` (`status="ready"`) or HTTP `503` (`status="not_ready"`).
- When Redis is unreachable during job submission, `xray_jobs.py` and `movement_jobs.py` record persistent `status="failed"` job rows with explicit broker error messages and never simulate predictions.
- When `worker` restarts while Redis is up, queued jobs remain persisted in PostgreSQL/Redis and are executed once the Celery worker reconnects.

## 4. Backup, Restore, Retention & Deletion Procedures

### Backup & Verification

```powershell
.\scripts\backup.ps1 -BackupDir .\work\backups\snapshot-1
```

Creates:
- `postgres.dump` (`pg_dump -Fc` custom compressed dump)
- `private_storage.tar.gz` (private scans and session landmark JSON files)
- `manifest.sha256` (SHA-256 digests of both files)

### Backup, Verification & Hardened Restore

```powershell
.\scripts\backup.ps1 -BackupDir .\work\backups\snapshot-1
.\scripts\restore.ps1 -BackupDir .\work\backups\snapshot-1 -ConfirmDestructive
```

- `backup.ps1` dynamically resolves the Compose project's `postgres` container and `/app/private_storage` Docker volume via `docker inspect` (never guessing from folder names), temporarily stops `api` and `worker` to coordinate writes, captures `postgres.dump` (`pg_dump -Fc`) and `private_storage.tar.gz`, writes `manifest.sha256` + `backup-meta.json`, and restarts services.
- `restore.ps1` **requires `-ConfirmDestructive`** and validates manifest completeness (`postgres.dump` + `private_storage.tar.gz`), SHA-256 digests, `pg_restore --list`, and `tar -tzvf` path/symlink safety **before** stopping writers or modifying DB/storage, then runs `python -m app.cli verify-storage-consistency` automatically after restoration.

### Retention vs. Deletion Policy (Auth Sessions vs. Clinical Data & Backups)

1. **Authentication Session Token Cleanup (`user_sessions` only):**
   ```powershell
   docker compose exec -T api python -m app.cli prune-expired-sessions --days 30
   ```
   Removes only expired/revoked authentication cookies/tokens (`user_sessions`). It **never deletes** clinical wrist cases, X-ray scans, rehabilitation sessions, landmark JSON files, or off-site backups.
2. **Authorized Clinical Data Deletion (Cases, Scans, Sessions & Landmarks):**
   - Owning patient or administrator may permanently delete individual sessions (`DELETE /api/v1/sessions/{session_id}`), individual scans (`DELETE /api/v1/scans/{scan_id}`), or full cases (`DELETE /api/v1/cases/{case_id}`), or an operator may run `python -m app.cli delete-case --case-id <id>`.
   - Each deletion atomically removes dependent DB rows (handling `ExerciseSession` -> `ExercisePlan` FK ordering), logs an `AuditEvent`, and unlinks all corresponding files (`original_rel_path`, `derivative_rel_path`, `sequence_rel_path`) inside `PRIVATE_STORAGE_DIR`.
3. **Raw Video & Backup Retention:** Raw video retention is disabled by default (bounded JSON landmarks only). Point-in-time backup archives persist outside live deletion transactions and must be rotated/expired under institutional IRB retention schedules. (Technical controls implemented here do not by themselves establish HIPAA/GDPR/MDR regulatory compliance.)
