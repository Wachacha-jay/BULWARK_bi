# Operations

## Environment variables
`SECRET_KEY` (32+ chars, required in production), `DATABASE_URL`, `BOOTSTRAP_ADMIN_EMAIL/PASSWORD` (creates the first admin only if absent), `UPLOAD_DIR`, `REPORT_DIR`, `MAX_UPLOAD_MB` (15), `LOG_LEVEL`, `CORS_ORIGINS`, `PROCESS_INLINE` (true = synchronous ingestion), `AUTO_REPORT` (true), `LOGIN_MAX_FAILURES`/`LOGIN_WINDOW_SECONDS`. Business rules and thresholds live in the `settings` table (Administration page).

## Weekly routine
1. Download/keep the four templates; fill; upload into one batch. 2. Review preview and exceptions. 3. Commit accepted rows (approve warnings only with a reason). 4. When all four datasets are committed the batch is complete: recommendations refresh and the weekly report is generated (official, or provisional if critical/reconciliation issues are open; policy `report_policy`).

## Logging & monitoring
JSON logs to stdout with request id, file id, batch id, dataset. Audit trail in `audit_events` (logins, uploads, commits, exports, corrections, settings, merges). `/api/health` for liveness/DB; `/api/monitoring` (UI: Data quality → Monitoring) for failed jobs, durations, open issues and their age. Docker log rotation is set in `docker-compose.yml` (retention = 10 × 20 MB). Secrets, passwords and tokens are never logged; error responses carry a request id but no stack trace.

## Backup and restore
`scripts/backup.sh` writes a PostgreSQL custom-format dump plus the uploaded source files; copy them off the server and keep 30+ days. `scripts/restore.sh <dump> [files.tgz]` replaces the database. **Rehearse a restore on a spare machine before you rely on it**, then compare dashboard totals with a saved weekly report.

## Security checklist
Terminate HTTPS at a reverse proxy; set strong `SECRET_KEY`; change the bootstrap password; create named users with least-privilege roles; use `salesperson_scope` for restricted users; keep `.env` out of version control; firewall PostgreSQL (the compose file does not publish its port); back up and test restores.

## Failure handling
Failed processing/commit leaves ledgers unchanged (rolled back). The file keeps its error and a Critical `job_failed` issue; use Retry (processing) or Commit again (commit). Duplicate exact files are rejected by hash; overlapping resends are skipped row by row.
