# Oracle Always Free Deployment

This guide is tailored for this repository and script:
- deploy/oracle_setup.sh

## 1. Create VM

1. Create an Oracle Cloud Always Free compute instance.
2. Use Ubuntu 22.04.
3. Add your SSH key.
4. Connect via SSH:

```bash
ssh ubuntu@YOUR_VM_PUBLIC_IP
```

## 2. Clone your repo

```bash
git clone YOUR_REPO_URL mogi-bot
cd mogi-bot
```

## 3. One-command setup

Run setup with only token:

```bash
DISCORD_TOKEN=YOUR_TOKEN bash deploy/oracle_setup.sh
```

Run setup with token and fast command sync guild:

```bash
DISCORD_TOKEN=YOUR_TOKEN COMMAND_GUILD_ID=YOUR_GUILD_ID bash deploy/oracle_setup.sh
```

Optional custom DB path:

```bash
DISCORD_TOKEN=YOUR_TOKEN DATABASE_PATH=data/mogi.db bash deploy/oracle_setup.sh
```

## 4. Verify service

```bash
sudo systemctl status mogitracker
journalctl -u mogitracker -f
```

## 5. Update flow

When you push new code:

```bash
cd ~/mogi-bot
git pull
./.venv/bin/pip install -r requirements.txt
sudo systemctl restart mogitracker
```

## 6. Back up SQLite database (recommended)

Create backup directory:

```bash
mkdir -p ~/backups
```

Simple daily backup cron job:

```bash
(crontab -l 2>/dev/null; echo "0 3 * * * cp ~/mogi-bot/data/mogi.db ~/backups/mogi-$(date +\%F).db") | crontab -
```

## Notes

- The script creates .env from .env.example if missing.
- If DISCORD_TOKEN is not passed, the script will finish but service cannot fully run until you set it in .env.
- Service name defaults to mogitracker.
- You can override defaults with env vars:
  - APP_DIR
  - SERVICE_NAME
  - RUN_USER
  - PYTHON_BIN
