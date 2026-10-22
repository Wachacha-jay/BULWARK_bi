#!/usr/bin/env bash
# Usage: scripts/backup.sh [outdir]   -> database dump + uploaded source files, timestamped
set -euo pipefail
OUT="${1:-./backups}"; TS=$(date +%Y%m%d_%H%M%S); mkdir -p "$OUT"
docker compose exec -T db pg_dump -U bulwark -d bulwark -Fc > "$OUT/bulwark_db_$TS.dump"
docker compose exec -T backend tar -C /data -czf - . > "$OUT/bulwark_files_$TS.tar.gz"
echo "Wrote $OUT/bulwark_db_$TS.dump and $OUT/bulwark_files_$TS.tar.gz"
find "$OUT" -name 'bulwark_*' -mtime +30 -delete   # keep 30 days; adjust to policy. Copy backups OFF this server too.
