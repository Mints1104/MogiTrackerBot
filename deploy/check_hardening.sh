#!/usr/bin/env bash
# Test hardening.conf in a throwaway service, without touching the running bot. Run on the VM:
#   bash ~/mogi-bot/deploy/check_hardening.sh
# Run it before installing a changed hardening.conf, and after adding a feature that writes files,
# runs programs or reads new places.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$(dirname "$HERE")"
UNIT=mogi-sandbox-test
FILE="/run/systemd/system/${UNIT}.service"

cleanup() { sudo rm -f "$FILE"; sudo systemctl daemon-reload; }
trap cleanup EXIT

{
  printf '[Service]\nType=oneshot\nUser=%s\nWorkingDirectory=%s\n' "$USER" "$APP"
  # Everything in hardening.conf except its start command.
  grep -v '^ExecStart' "$HERE/hardening.conf"
  # Through bash because SELinux stops systemd running programs in a home folder directly.
  printf 'ExecStart=/bin/bash -c "exec %s/.venv/bin/python -B %s/hardening_probe.py"\n' "$APP" "$HERE"
} | sudo tee "$FILE" >/dev/null
sudo systemctl daemon-reload

START="@$(date +%s)"
STATUS=0
sudo systemctl start "$UNIT" 2>/dev/null || STATUS=$?
sudo journalctl -u "$UNIT" --since "$START" -o cat --no-pager
exit "$STATUS"
