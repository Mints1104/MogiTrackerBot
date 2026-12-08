# Oracle Always Free Deployment

This guide covers the production setup: an Oracle Cloud Always Free VM running **Oracle Linux 9**
(default user `opc`, `dnf`, Python 3.9), with the bot as the `mogitracker` systemd service. The setup
script `deploy/oracle_setup.sh` also works on Ubuntu (`apt`) if you pick that image instead.

## 1. Create VM

1. Create an Oracle Cloud Always Free compute instance with the Oracle Linux 9 image.
2. Add your SSH key.
3. Connect via SSH:

```bash
ssh -i ~/.ssh/YOUR_KEY opc@YOUR_VM_PUBLIC_IP
```

## 2. Get the code onto the VM

Either clone the repo:

```bash
sudo dnf install -y git
git clone YOUR_REPO_URL mogi-bot
cd mogi-bot
```

or copy it over from your machine with `scp -r` into `~/mogi-bot`.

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

The script installs Python, creates `.venv`, installs `requirements.txt`, creates `.env` from
`.env.example`, opens the overlay port in firewalld (if firewalld is running), and installs and starts
the systemd service.

## 4. Stream overlay

The overlay web server listens on `OVERLAY_PORT` (8080 by default). For OBS to reach it:

1. Set `OVERLAY_PUBLIC_URL=http://YOUR_VM_PUBLIC_IP:8080` in `.env`.
2. Add an ingress rule for TCP 8080 to the VM subnet's security list in the OCI console
   (Networking → Virtual cloud networks → your VCN → Security Lists).
3. The VM's own firewall (firewalld) also needs the port open. The setup script does this; by hand:

   ```bash
   sudo firewall-cmd --permanent --add-port=8080/tcp
   sudo firewall-cmd --reload
   ```

4. Fetch the course icons: `./.venv/bin/python scripts/fetch_track_icons.py`.

## 5. Verify service

```bash
sudo systemctl status mogitracker --no-pager -l
sudo journalctl -u mogitracker -n 80 --no-pager
```

Look for `Logged in as ...` and no tracebacks.

## 6. Update flow

Copy the changed files from your machine, keeping their paths:

```bash
scp -i ~/.ssh/YOUR_KEY bot.py opc@YOUR_VM_PUBLIC_IP:~/mogi-bot/bot.py
scp -i ~/.ssh/YOUR_KEY mogi_tracker/*.py opc@YOUR_VM_PUBLIC_IP:~/mogi-bot/mogi_tracker/
```

(or `git pull` in `~/mogi-bot` if the VM has a clone). Then on the VM:

```bash
cd ~/mogi-bot
# only if requirements.txt changed:
./.venv/bin/pip install -r requirements.txt
sudo systemctl restart mogitracker
```

## 7. Back up SQLite database (recommended)

`scripts/backup_db.py` uses SQLite's backup API, so it takes a consistent copy even while the bot is
writing (a plain `cp` of the live file can save a corrupt one). It checks the copy's integrity and keeps
the newest 14 daily backups in `~/backups`.

Daily backup cron job at 03:00:

```bash
mkdir -p ~/backups
(crontab -l 2>/dev/null; echo "0 3 * * * cd ~/mogi-bot && ./.venv/bin/python scripts/backup_db.py ~/backups --keep 14 >> ~/backups/backup.log 2>&1") | crontab -
```

If you set up the old `cp` backup job, remove that line first with `crontab -e`.

These backups live on the same VM, so they don't survive losing it. On Windows, `scripts/pull_backups.ps1`
downloads new ones to `D:\Backups\MogiTracker` (keeping the newest 60) and logs to `pull.log` there:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pull_backups.ps1 -Remote opc@YOUR_VM_PUBLIC_IP -Key C:\path\to\key
```

Run it daily with Task Scheduler, with "Run task as soon as possible after a scheduled start is missed"
ticked.

## Notes

- The script creates .env from .env.example if missing.
- If DISCORD_TOKEN is not passed, the script will finish but service cannot fully run until you set it in .env.
- Production runs Python 3.9 (Oracle Linux 9's `python3`); keep dependencies on versions that support it.
- Service name defaults to mogitracker.
- You can override defaults with env vars:
  - APP_DIR
  - SERVICE_NAME
  - RUN_USER
  - PYTHON_BIN
