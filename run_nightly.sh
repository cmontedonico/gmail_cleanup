#!/bin/bash
# Nightly Gmail cleanup + digest
# Executed by launchd at 22:00

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV="$SCRIPT_DIR/.venv"
LOG_DIR="$SCRIPT_DIR/logs"
LOG_FILE="$LOG_DIR/nightly_$(date +%Y%m%d_%H%M%S).log"

mkdir -p "$LOG_DIR"

{
    echo "=== Gmail Nightly Run: $(date) ==="
    echo ""

    # Activate venv
    source "$VENV/bin/activate"

    # Step 1: Cleanup
    echo "--- Running cleanup ---"
    python "$SCRIPT_DIR/cleanup.py" 2>&1 || echo "Cleanup failed with exit code $?"
    echo ""

    # Step 2: Digest (includes cleanup report)
    echo "--- Running digest ---"
    python "$SCRIPT_DIR/digest.py" 2>&1 || echo "Digest failed with exit code $?"
    echo ""

    echo "=== Done: $(date) ==="
} | tee "$LOG_FILE"

# Keep only last 30 days of logs
find "$LOG_DIR" -name "*.log" -mtime +30 -delete 2>/dev/null || true
find "$LOG_DIR" -name "cleanup_*.json" -mtime +30 -delete 2>/dev/null || true
