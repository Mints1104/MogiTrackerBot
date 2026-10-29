#!/usr/bin/env bash
set -euo pipefail

# Oracle Cloud setup script for Mogi Tracker Bot. Production runs Oracle Linux 9 (dnf);
# Ubuntu (apt) images work too.
# Usage examples:
#   bash deploy/oracle_setup.sh
#   DISCORD_TOKEN=xxx COMMAND_GUILD_ID=123 bash deploy/oracle_setup.sh
#   APP_DIR=/home/opc/mogi-bot SERVICE_NAME=mogitracker bash deploy/oracle_setup.sh

APP_DIR="${APP_DIR:-$PWD}"
SERVICE_NAME="${SERVICE_NAME:-mogitracker}"
RUN_USER="${RUN_USER:-$USER}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if [ ! -f "$APP_DIR/bot.py" ]; then
  echo "bot.py not found in APP_DIR: $APP_DIR"
  echo "Set APP_DIR to your project path, then re-run."
  exit 1
fi

if command -v dnf >/dev/null 2>&1; then
  echo "==> Installing packages with dnf"
  # Oracle Linux 9's python3 (3.9) includes venv.
  sudo dnf install -y python3 python3-pip git
elif command -v apt >/dev/null 2>&1; then
  echo "==> Installing packages with apt"
  sudo apt update
  sudo apt install -y python3 python3-venv python3-pip git
else
  echo "Neither dnf nor apt found; install python3 (with venv), pip and git yourself, then re-run."
  exit 1
fi

echo "==> Creating virtual environment"
cd "$APP_DIR"
"$PYTHON_BIN" -m venv .venv

if [ ! -f "$APP_DIR/requirements.txt" ]; then
  echo "requirements.txt not found in APP_DIR: $APP_DIR"
  exit 1
fi

echo "==> Installing Python dependencies"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

echo "==> Preparing .env"
if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
fi

if [ -n "${DISCORD_TOKEN:-}" ]; then
  if grep -q '^DISCORD_TOKEN=' "$APP_DIR/.env"; then
    sed -i "s|^DISCORD_TOKEN=.*|DISCORD_TOKEN=${DISCORD_TOKEN}|" "$APP_DIR/.env"
  else
    echo "DISCORD_TOKEN=${DISCORD_TOKEN}" >> "$APP_DIR/.env"
  fi
fi

if [ -n "${COMMAND_GUILD_ID:-}" ]; then
  if grep -q '^COMMAND_GUILD_ID=' "$APP_DIR/.env"; then
    sed -i "s|^COMMAND_GUILD_ID=.*|COMMAND_GUILD_ID=${COMMAND_GUILD_ID}|" "$APP_DIR/.env"
  else
    echo "COMMAND_GUILD_ID=${COMMAND_GUILD_ID}" >> "$APP_DIR/.env"
  fi
fi

if [ -n "${DATABASE_PATH:-}" ]; then
  if grep -q '^DATABASE_PATH=' "$APP_DIR/.env"; then
    sed -i "s|^DATABASE_PATH=.*|DATABASE_PATH=${DATABASE_PATH}|" "$APP_DIR/.env"
  else
    echo "DATABASE_PATH=${DATABASE_PATH}" >> "$APP_DIR/.env"
  fi
fi

if grep -q '^DISCORD_TOKEN=$' "$APP_DIR/.env" || ! grep -q '^DISCORD_TOKEN=' "$APP_DIR/.env"; then
  echo ""
  echo "DISCORD_TOKEN is still empty in $APP_DIR/.env"
  echo "Set it now, then restart service:"
  echo "  nano $APP_DIR/.env"
fi

OVERLAY_PORT_VALUE="$(grep -E '^OVERLAY_PORT=' "$APP_DIR/.env" | tail -n 1 | cut -d= -f2 | tr -d '[:space:]' || true)"
OVERLAY_PORT_VALUE="${OVERLAY_PORT_VALUE:-8080}"
if [ "$OVERLAY_PORT_VALUE" != "0" ] && command -v firewall-cmd >/dev/null 2>&1 && sudo firewall-cmd --state >/dev/null 2>&1; then
  echo "==> Opening overlay port ${OVERLAY_PORT_VALUE}/tcp in firewalld"
  sudo firewall-cmd --permanent --add-port="${OVERLAY_PORT_VALUE}/tcp"
  sudo firewall-cmd --reload
  echo "    Also add an ingress rule for TCP ${OVERLAY_PORT_VALUE} to the subnet's security list in the OCI console."
fi

echo "==> Creating systemd service: $SERVICE_NAME"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
sudo tee "$SERVICE_FILE" >/dev/null <<EOF
[Unit]
Description=Mogi Tracker Discord Bot
After=network.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=${APP_DIR}/.venv/bin/python ${APP_DIR}/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

echo "==> Enabling and starting service"
sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE_NAME"
sudo systemctl restart "$SERVICE_NAME"

echo "==> Done"
echo "Service status:"
echo "  sudo systemctl status ${SERVICE_NAME}"
echo "Logs:"
echo "  journalctl -u ${SERVICE_NAME} -f"
