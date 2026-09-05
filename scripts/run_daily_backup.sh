#!/usr/bin/env bash
# ==============================================================================
# LearnyLabs PostgreSQL Daily Cloudflare R2 Backup Runner
# Schedule: 0 2 * * * (Runs at 02:00 AM daily)
# Retention: Retains the latest 14 backups, removing older ones
# ==============================================================================

set -euo pipefail

# Determine script and project paths
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOGS_DIR="${BACKEND_DIR}/logs"
LOG_FILE="${LOGS_DIR}/postgres_backup.log"
PYTHON_BIN="${BACKEND_DIR}/venv/bin/python"

# Ensure logs directory exists
mkdir -p "${LOGS_DIR}"

# Ensure virtualenv python exists; fallback to system python3 if needed
if [ ! -x "${PYTHON_BIN}" ]; then
    if command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3)"
    else
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] Python binary not found!" >> "${LOG_FILE}"
        exit 1
    fi
fi

# Ensure pg_dump is available in PATH
if ! command -v pg_dump >/dev/null 2>&1; then
    for p in /usr/lib/postgresql/*/bin /usr/bin; do
        if [ -x "${p}/pg_dump" ]; then
            export PATH="${p}:${PATH}"
            break
        fi
    done
fi

echo "======================================================================" >> "${LOG_FILE}"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting scheduled PostgreSQL backup to R2..." >> "${LOG_FILE}"

"${PYTHON_BIN}" "${SCRIPT_DIR}/backup_postgres_r2.py" \
    --retention 14 \
    --prefix "backups/postgres" \
    --env-file "${BACKEND_DIR}/.env" \
    >> "${LOG_FILE}" 2>&1

EXIT_CODE=$?

if [ ${EXIT_CODE} -eq 0 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup completed successfully." >> "${LOG_FILE}"
else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] Backup failed with exit code ${EXIT_CODE}!" >> "${LOG_FILE}"
fi
echo "======================================================================" >> "${LOG_FILE}"

exit ${EXIT_CODE}
