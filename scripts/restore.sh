#!/usr/bin/env bash
# Usage: scripts/restore.sh <db.dump> [files.tar.gz]
# WARNING: replaces the current database. Test on a spare machine first (see docs/OPERATIONS.md).
set -euo pipefail
[ -f "${1:-}" ] || { echo "usage: $0 <db.dump> [files.tar.gz]"; exit 1; }
read -r -p "This REPLACES the live database. Type RESTORE to continue: " ok; [ "$ok" = "RESTORE" ] || exit 1
docker compose stop backend web
docker compose exec -T db psql -U bulwark -d postgres -c "DROP DATABASE IF EXISTS bulwark WITH (FORCE);" -c "CREATE DATABASE bulwark OWNER bulwark;"
docker compose exec -T db pg_restore -U bulwark -d bulwark --no-owner < "$1"
[ -n "${2:-}" ] && docker compose run --rm -T backend sh -c "tar -C /data -xzf -" < "$2"
docker compose up -d backend web
echo "Restore complete. Verify: curl http://localhost:8080/api/health and compare dashboard totals with a pre-backup report."
