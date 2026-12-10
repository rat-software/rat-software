# Running RAT with Docker

RAT runs in containers: the server only needs Docker, not a particular Python, Chrome or PostgreSQL version.
The same setup runs on a live server, a staging server and your own computer.

| Machine | Runs | Set up with |
|---|---|---|
| **web server** (your domain, e.g. tool.rat-software.org) | PostgreSQL, frontend, export worker, storage service, Caddy (HTTPS) | `docker/rat setup web` |
| **backend server(s)** | scraper, classifiers, query sampler (Chrome) | `docker/rat setup backend` |
| **staging server / your computer** | everything on one machine | `docker/rat setup all` |

Frontend, storage and database stay on one machine: they talk to each other inside it, and only the web
ports are open. The backends run elsewhere because Chrome needs a lot of memory, and so a scraper that gets
blocked by a search engine does not put the address of your website on a block list.

All data is kept in Docker volumes (database, saved pages, exports, logs, certificates) and survives
updates and restarts. The settings with passwords are in `docker/web.env` and `docker/backend.env`; they are
not in Git.

Everything is done with one command, `docker/rat`:

```bash
docker/rat status            # what runs, and whether it is healthy
docker/rat logs              # follow the output (docker/rat logs frontend | export-worker | storage | db | caddy | backend)
docker/rat update            # backup of the database, newest code of this branch, rebuild, restart
docker/rat refresh           # same code, fresh images: newest Chrome and security updates (monthly)
docker/rat backup            # database + saved pages + settings into docker/backups/<date>
docker/rat stop | start | restart
docker/rat add-user          # create a researcher account (asks for e-mail and password)
docker/rat check             # check-setup: secrets, database, storage, mail ...
docker/rat flask <command>   # any flask command, e.g. docker/rat flask schema-check
docker/rat psql              # SQL console of the database (web server)
```

## 1. Prepare the server

A Linux server with an x86-64 processor (Google Chrome exists only for x86-64), Debian 12/13 or Ubuntu 24.04.
Rough sizes: web server 2-4 CPU cores, 4 GB memory and enough disk for the saved pages (they grow with every
study: plan generously, see `du -sh` of your current storage folder); backend server 4 cores, 8 GB memory.

```bash
# a user for RAT (log in as this user from now on; see DEPLOYMENT.md, "Securing the servers")
sudo adduser rat && sudo usermod -aG sudo rat

# Docker (official installation script) and git
curl -fsSL https://get.docker.com | sudo sh
sudo apt install -y git
sudo usermod -aG docker rat        # log out and in again afterwards
```

Firewall (see DEPLOYMENT.md, "Securing the servers"): open 22 (SSH) everywhere, 80 and 443 on the web server.
**Docker opens the ports it publishes past ufw.** RAT publishes only 80/443 (Caddy) and, if you allow it,
the database port; the database protects itself with an address list (step 3).

## 2. Get RAT

```bash
cd ~ && git clone https://github.com/rat-software/rat-software.git && cd rat-software
```

## 3. Web server

```bash
docker/rat setup web          # creates docker/web.env with new secrets
nano docker/web.env           # address, e-mail, reCAPTCHA
docker/rat start              # builds and starts everything (the first time takes a few minutes)
docker/rat add-user           # your first account: answer "y" for super admin
docker/rat check
```

In `docker/web.env`:

- `RAT_SITE_ADDRESS=tool.rat-software.org` (your domain): Caddy gets a free HTTPS certificate by itself as soon as
  the domain's DNS entry points to this server. Without a domain (only an IP address): `RAT_SITE_ADDRESS=:80`
  (plain http; reCAPTCHA does not work then, see DEPLOYMENT.md, staging).
- `RAT_BASE_URL=https://tool.rat-software.org` (links in e-mails; the browser also loads the saved screenshots
  from `<RAT_BASE_URL>/storage`).
- e-mail: **`SECURITY_EMAIL_SENDER`** (without it, e-mails go out from a placeholder address and
  `docker/rat check` warns), mail server access, reCAPTCHA keys for your domain.
- **Backend servers on other machines:** `DB_BACKEND_HOSTS` = their IP addresses (separated by spaces) and
  `DB_PUBLISH=0.0.0.0:5432`. Only these addresses get into the database, only with the password and only
  encrypted; everybody else is refused even though the port is open.

**Moving an existing RAT installation?** Then do not keep the generated secrets: take `SECRET_KEY`,
`SECURITY_PASSWORD_SALT`, `LLM_SECRET_KEY` and the e-mail and reCAPTCHA values from the old server. Follow
[MIGRATION.md](MIGRATION.md).

## 4. Backend servers

```bash
docker/rat setup backend
nano docker/backend.env
docker/rat start
docker/rat logs backend       # "backend settings written ...", then the scraper's messages
```

In `docker/backend.env`:

- `RAT_JOB_SERVER`: a name per backend server (`backend-1`, `backend-2`); it appears in the logs.
- `RAT_DB_HOST`: the web server's domain or IP address; `RAT_DB_PASSWORD`: `DB_PASSWORD` of the web server.
- `RAT_STORAGE_URL=https://tool.rat-software.org/storage`; `RAT_STORAGE_API_KEY`: `API_UPLOAD_KEY` of the web
  server.
- The database connection is always encrypted (`PGSSLMODE=require`).
- Query sampler (Google Ads keyword ideas), if you use it: put its settings into `docker/query_sampler.env`
  (see `rat-backend/query_sampler/.env.tpl`) and run `docker/rat restart`.

## 5. Day to day

**Updates by hand:** `docker/rat update` backs up the database (`docker/backups/`, the newest 10 are kept),
brings the code to the newest commit of the branch, rebuilds the images and restarts what changed; the
frontend container runs the database migration when it starts. Update the web server first, then the
backends. Automatic updates from GitHub: [DEPLOYMENT.md](../DEPLOYMENT.md) (set `MODE=docker` in
`/etc/rat-deploy.conf`).

**Keep Chrome and the system up to date (monthly).** Docker builds from its cache: without a fresh build,
Chrome in the backend stays at the version of the first build (an old Chrome stands out to anti-bot systems)
and the system packages get no security updates. `docker/rat refresh` rebuilds all images of this machine
from the newest base images with the same code (backup of the database first; a few minutes; the services
restart once). Once a month by cron, on every server (`crontab -e` as the user rat):

```cron
0 4 1 * * cd ~/rat-software && docker/rat refresh > ~/rat-refresh.log 2>&1
```

PostgreSQL and Caddy only get updates within their version (18.x, 2.x). Changing to a new PostgreSQL main
version (e.g. 19) is a planned step with a dump and restore, not part of refresh.

**Backups away from the server.** A backup on the same disk does not help when the server is lost. Every
night, for example with cron (`crontab -e` as the user rat):

```cron
30 3 * * * cd ~/rat-software && docker/rat backup ~/rat-backups/latest > ~/rat-backups/backup.log 2>&1 && rsync -a --delete ~/rat-backups/latest/ <user>@<backup-host>:rat/
```

`<backup-host>`: a storage space of another provider (e.g. a storage box) reached with an SSH key. Try a
restore now and then (MIGRATION.md, step 3, on a test machine).

**Disk space for saved pages.** Saved result pages take most of the space (about 2 MB each). With
`STORAGE_RETENTION_MONTHS=6` in `docker/web.env` (then `docker/rat restart`), RAT removes the saved pages of a
study 6 months after its last saved page or answer, after an e-mail to the researchers 30 and 7 days before
(see UPGRADE.md). With `STORAGE_STRIP_SCREENSHOTS_DAYS=30`, the screenshots of pages only classifiers use are
removed 30 days after saving (the HTML stays): in 2026 such pages were 99 % of the saved pages of the RAT
server. `docker/rat flask page-retention` shows what is due when.

**Usage figures in Google Sheets (only the live server).** `flask sync-analytics` writes yesterday's usage figures
into the Google Sheet "RAT Analytics Dashboard" with a Google service account. Put its key file on the live server
as `docker/private/google-service-account.json` (`chmod 600`; the folder is not in Git and not in the images),
then once a day by cron (`crontab -e` as the user rat):

```cron
15 0 * * * cd ~/rat-software && docker/rat flask sync-analytics >> ~/rat-analytics.log 2>&1
```

Without the file nothing is sent: a staging server or a copy for tests never writes into the sheet.

**Something does not work:** `docker/rat status` (a container that restarts all the time shows it there),
then `docker/rat logs <service>`. The log page of RAT (`/admin/logs`) shows the messages of all servers.

## Trying it on your own computer

With Docker Desktop (Windows, macOS) or Docker on Linux, in a terminal (on Windows: Git Bash):

```bash
docker/rat setup all
# in docker/web.env: HTTP_PORT=8080, DB_PUBLISH=127.0.0.1:55432, RAT_BASE_URL=http://localhost:8080,
#                    RECAPTCHA_DISABLED=True, MAIL_SIMULATE=True (local tests only)
docker/rat start
docker/rat add-user
```

RAT is then at http://localhost:8080. `docker/rat stop` stops it; the data stays until you remove the volumes
(`docker compose -f docker/compose.web.yml --env-file docker/web.env down -v` deletes everything).
