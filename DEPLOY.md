# Ubuntu VM Deployment Guide

Simple step-by-step guide to deploy the Enterprise Support AI Agent on a single Ubuntu 22.04/24.04 VM.

---

## 1. VM Size & Disk Estimate

- **RAM**: **At least 4 GB RAM** (measured idle container usage is ~1.0 GB for `backend`, `mysql`, `chromadb`, and `frontend`, plus ~50 MB for Caddy and extra headroom for embedding inference and Docker builds).
- **CPU**: 2 vCPUs recommended.
- **Disk**: **At least 25–30 GB SSD** (~3 GB Ubuntu OS, ~5 GB Docker images & cached ML models, plus space for MySQL, ChromaDB, uploaded PDFs, and temporary backups).

---

## 2. Server Access (SSH Key) & Firewall

1. Create the VM with your **SSH public key** (do not use password login).
2. Connect as a sudo user and disable SSH password authentication in `/etc/ssh/sshd_config`:
   ```bash
   sudo sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
   sudo systemctl reload ssh
   ```
3. Enable UFW firewall allowing **only** SSH from your IP (`<YOUR_IP>`), plus HTTP (`80`) and HTTPS (`443`):
   ```bash
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow from <YOUR_IP> to any port 22 proto tcp
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw enable
   sudo ufw status
   ```

---

## 3. Point Your Domain to the Server

1. In your DNS provider, create an **A record** for `<YOUR_DOMAIN>` pointing to `<YOUR_SERVER_PUBLIC_IP>`.
2. Confirm DNS has propagated before starting Caddy:
   ```bash
   dig +short <YOUR_DOMAIN>
   ```

---

## 4. Install Docker & Clone the Private Repo

1. Install Docker Engine and the Compose plugin:
   ```bash
   sudo apt-get update
   sudo apt-get install -y ca-certificates curl git python3
   sudo install -m 0755 -d /etc/apt/keyrings
   sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
   sudo chmod a+r /etc/apt/keyrings/docker.asc
   echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
   sudo apt-get update
   sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
   sudo usermod -aG docker "$USER"
   ```
   Log out and back in so the `docker` group takes effect.
2. Clone your private repository using a **read-only Deploy Key** (recommended over personal tokens):
   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/deploy_key -N ""
   cat ~/.ssh/deploy_key.pub
   ```
   Add the public key as a read-only Deploy Key in your Git host, then clone:
   ```bash
   GIT_SSH_COMMAND="ssh -i ~/.ssh/deploy_key" git clone git@<GIT_HOST>:<ORG>/<REPO>.git
   cd <REPO>
   ```

---

## 5. Create `.env.prod` on the Server

Copy the template and lock down file permissions:

```bash
cp .env.prod.example .env.prod
chmod 600 .env.prod
```

Generate fresh strong secrets (never reuse dev passwords):

```bash
openssl rand -hex 24   # use for JWT_SECRET (>= 32 chars)
openssl rand -hex 12   # use for ADMIN_PASSWORD (>= 12 chars)
openssl rand -hex 12   # use for MYSQL_PASSWORD (>= 12 chars)
openssl rand -hex 12   # use for MYSQL_ROOT_PASSWORD (>= 12 chars)
```

Edit `.env.prod` and set:
- `APP_ENV=production`
- `DOMAIN=<YOUR_DOMAIN>`
- `CORS_ORIGINS=https://<YOUR_DOMAIN>`
- `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD`
- `GEMINI_API_KEY` (your production key)

---

## 6. Start, Check Health, Create Users & Upload Documents

1. Build and start all services:
   ```bash
   docker compose -p support-prod -f docker-compose.prod.yml --env-file .env.prod up -d --build
   ```
2. Wait ~30 seconds and verify all 5 containers are running/healthy and `/api/health` returns `200`:
   ```bash
   docker compose -p support-prod -f docker-compose.prod.yml ps
   curl -i https://<YOUR_DOMAIN>/api/health
   ```
3. Open `https://<YOUR_DOMAIN>` in your browser and log in with `ADMIN_EMAIL` and `ADMIN_PASSWORD`.
4. Upload text-based PDFs in the **Upload PDFs** tab and select allowed roles (`employee`, `approver`, `admin`).
5. Create `employee` and `approver` accounts by calling `POST /api/users` with your admin JWT (or via an admin script inside `backend`).

---

## 7. Update, Rollback & Logs

- **View logs**:
  ```bash
  docker compose -p support-prod -f docker-compose.prod.yml logs -f --tail 100 backend
  docker compose -p support-prod -f docker-compose.prod.yml logs -f --tail 100 caddy
  ```
- **Update**:
  1. Take a backup first (see Section 8).
  2. Pull and rebuild:
     ```bash
     git pull
     docker compose -p support-prod -f docker-compose.prod.yml --env-file .env.prod up -d --build
     ```
- **Rollback**:
  1. Check out the previous working commit/tag and rebuild:
     ```bash
     git checkout <PREVIOUS_COMMIT_OR_TAG>
     docker compose -p support-prod -f docker-compose.prod.yml --env-file .env.prod up -d --build
     ```
  2. **Database note**: If the failed update added or modified MySQL tables/columns or ChromaDB data, also restore the pre-update backup using `scripts/restore.py`.

---

## 8. Scheduled Backups (Off-Server) & Restore

1. Create a nightly cron job (`crontab -e`) that runs `scripts/backup.py` and copies the archive off the VM (for example via `rsync` to a backup server or `rclone` to object storage):
   ```cron
   0 2 * * * cd /home/<USER>/<REPO> && python3 scripts/backup.py --project support-prod --compose-file docker-compose.prod.yml --env-file .env.prod && rsync -az ~/company-support-backups/ <BACKUP_USER>@<BACKUP_HOST>:/backups/company-support/
   ```
2. **Restore** from a backup directory (prompts for `RESTORE` confirmation):
   ```bash
   python3 scripts/restore.py --backup-path ~/company-support-backups/<BACKUP_FOLDER> --project support-prod --compose-file docker-compose.prod.yml --env-file .env.prod
   ```

---

## 9. Final Test Checklist

- [ ] `https://<YOUR_DOMAIN>` loads over valid HTTPS (Caddy certificate).
- [ ] `GET https://<YOUR_DOMAIN>/api/health` returns `200` with `{"status":"ok","mysql":"ok","chromadb":"ok"}`.
- [ ] `GET https://<YOUR_DOMAIN>/api/docs` and `/api/openapi.json` return `404`.
- [ ] Response headers include `Strict-Transport-Security`, `Content-Security-Policy`, `X-Frame-Options: DENY`, and `X-Content-Type-Options: nosniff`.
- [ ] External port scan confirms only `80`, `443`, and `22` (restricted to your IP) are reachable; `3306` and `8000` are closed.
- [ ] Admin can log in and upload a PDF; unauthorized roles cannot retrieve restricted chunks.
- [ ] Chat answers cite `[document_name, page]` or return `"I don't know."` when no evidence exists.
- [ ] Ticket/leave creation requires **Confirm** button; approver can approve/reject another user's leave (self-approval returns `403`).
- [ ] Repeated failed logins or excessive chat requests return `429`.
- [ ] Backup and off-server copy succeed, and restore was tested on a separate test environment.
