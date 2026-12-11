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

**Your own RAT.** RAT is open source (GPL-3.0). A university or research institute can run its own RAT with
this guide, independent of the RAT project's servers: its own domain, database, accounts and data. What such
an installation sets differently: [Running RAT for your institution](#running-rat-for-your-institution).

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

## Overview: a new server in 10 steps

1. Domain: DNS entry for the server (step 0).
2. E-mail and reCAPTCHA: allow the new domain (step 0).
3. Server: user, SSH key, firewall, Docker (step 1).
4. Get the code; choose the branch (step 2).
5. `docker/rat setup web | backend | all`.
6. Fill in `docker/web.env` (and `docker/backend.env`).
7. `docker/rat start`.
8. `docker/rat add-user` (first account: super admin).
9. `docker/rat check`: every line OK, including "test e-mail sent".
10. Try it: log in, a small study, the extension from your own server, an export (step 6).

## 0. Before you start: domain, e-mail, reCAPTCHA

**DNS entry.** Set an `A` record for the server's name (e.g. `tool.rat-software.org` or
`test.rat-software.org`) to its IPv4 address. Set it where the domain's DNS is managed: that is the provider
named in the domain's name servers, not necessarily the provider of the server (for rat-software.org the name
servers are WordPress.com's, so the entries are made there). An `AAAA` record is only needed if the server has
an IPv6 address you want to use. Check before step 7, from any computer:

```bash
nslookup test.rat-software.org          # Windows PowerShell: Resolve-DnsName test.rat-software.org
```

It must show the server's address. Caddy asks for the HTTPS certificate when it starts; if the name does not
point to the server yet, it tries again by itself later (`docker/rat logs caddy`).

**E-mail.** RAT sends e-mails for registration, password reset and finished exports, from
`SECURITY_EMAIL_SENDER`, e.g. `RAT <noreply@rat-software.org>`. Any mail server works (settings in
`docker/web.env`):

- Resend (the default): the domain after the `@` must be verified at Resend (DNS entries `send` and
  `resend._domainkey`); a new server name under the same domain needs nothing new. Put the Resend API key into
  `MAIL_PASSWORD`.
- Your institution's mail server: ask your IT for server, port, user and password, and for a sender address
  you may use. Port 465: `MAIL_USE_SSL=True`; port 587: `MAIL_USE_SSL=False` and `MAIL_USE_TLS=True`.

**reCAPTCHA.** The keys belong to a list of domains. Add the new server name in the reCAPTCHA admin console
(https://www.google.com/recaptcha/admin, the key's settings, "Domains"), or create keys for it.

## 1. Prepare the server

A Linux server with an x86-64 processor (Google Chrome exists only for x86-64), Debian 12/13 or Ubuntu 24.04 or
newer (tried on Ubuntu 26.04).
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

Log in with an SSH key, not a password (DEPLOYMENT.md, "Securing the servers"; with PuTTY: the key file under
Connection > SSH > Auth > Credentials). Check afterwards, as the user rat: `docker run --rm hello-world`.

Firewall (see DEPLOYMENT.md, "Securing the servers"): open 22 (SSH) everywhere, 80 and 443 on the web server:

```bash
sudo ufw allow 22/tcp && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw enable
```

**Docker opens the ports it publishes past ufw.** RAT publishes only 80/443 (Caddy) and, if you allow it,
the database port; the database protects itself with an address list (step 3).

## 2. Get RAT

```bash
cd ~ && git clone https://github.com/rat-software/rat-software.git && cd rat-software
git checkout staging          # only on a staging/test server; the live servers stay on main
```

`docker/rat update` later always brings the newest code of the branch that is checked out here.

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
- **Who runs this RAT:** `RAT_PRIVACY_URL`, `RAT_IMPRINT_URL`, `RAT_CONTACT_URL` (links at the bottom of every
  page) and `RAT_CONTACT_EMAIL` (gets the contact form and the users' feedback). Empty means the RAT project's
  at rat-software.org: right only for the RAT project's own servers.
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
- Query sampler (Google Ads keyword ideas), if you use it: `docker/query_sampler.env`, see
  [Query sampler](#query-sampler-optional).

## 5. Everything on one machine (staging or test server)

A staging/test server runs web and backend together, with its own, fresh database (no copy of the live data):

```bash
docker/rat setup all          # web.env with new secrets; backend.env gets the database password and storage key
nano docker/web.env           # RAT_SITE_ADDRESS=test.rat-software.org, RAT_BASE_URL=https://test.rat-software.org,
                              # SECURITY_EMAIL_SENDER=RAT Test <noreply@rat-software.org>, MAIL_PASSWORD, reCAPTCHA keys
nano docker/backend.env       # RAT_JOB_SERVER=test (the rest is filled in by setup)
docker/rat start
docker/rat add-user           # "y" for super admin
docker/rat check
```

Leave `MAIL_SIMULATE` and `RECAPTCHA_DISABLED` off: they are for your own computer only, and check-setup fails
with them on a server. No key file in `docker/private/`: a staging server never writes usage figures into the
Google Sheet. More on staging and automatic deployment: [DEPLOYMENT.md](../DEPLOYMENT.md).

## 6. Is it working?

`docker/rat check` shows one line per test; all must say OK, and the last ones send a test e-mail to the
sender address (look into that mailbox, also into spam). `docker/rat status` shows every container as
"running" or "healthy". Then try it in the browser:

1. Open `https://<your domain>`, log in with the account from `add-user`.
2. Create a small study: 2-3 search queries, one or two search engines, a few classifiers.
3. Download the browser extension **from this server** (the link in RAT) and collect the results.
4. Saved pages: the study shows them with screenshots; the classifier results appear after a few minutes
   (`docker/rat logs backend`).
5. Export the study, once with the archive of saved pages.

## Database access from your computer (e.g. DBeaver)

The database port is only open on the server itself (`DB_PUBLISH=127.0.0.1:5432`); reach it through SSH:

- DBeaver: new PostgreSQL connection, host `localhost`, port `5432`, database `rat`, user `rat`, password
  `DB_PASSWORD` from `docker/web.env` (48 characters; show it on the server with
  `grep ^DB_PASSWORD= docker/web.env | cut -d= -f2-`). On the tab "SSH": host = the server's name, user `rat`,
  authentication "Public Key" with your key file.
- Without DBeaver: `docker/rat psql` on the server.

## Running RAT for your institution

Everything above works the same for every installation. What an institution other than the RAT project sets
in `docker/web.env`, besides its domain, e-mail and reCAPTCHA keys:

| Setting | What for |
|---|---|
| `RAT_PRIVACY_URL` | your privacy policy (link at the bottom of every page, also for participants) |
| `RAT_IMPRINT_URL` | your legal notice (imprint) |
| `RAT_CONTACT_URL` | your contact page |
| `RAT_CONTACT_EMAIL` | gets the messages of the contact form and the users' feedback |

`docker/rat check` warns as long as a server outside rat-software.org still uses the RAT project's values.

**You are the operator.** With your own RAT, your institution is responsible for the data in it (under the
GDPR: the controller): researcher accounts, participants' answers, the saved web pages, the logs. Ask your data
protection officer. Your privacy policy should name, among others, the mail service you use, Google reCAPTCHA
on the registration and login forms, and, if you use them, the query sampler (Google Ads) and the usage figures
in a Google Sheet. Participants see the consent text of each study, which the researchers write.

**What is not needed:** the browser extension works with every RAT (results are uploaded as a file), and
nothing is sent to the RAT project: the usage figures go only to a Google Sheet of your own, and only if you
set it up.

**Optional:** the query sampler (needs a Google Ads account) and usage figures in a Google Sheet, see the two
sections below.

**Updates:** your servers stay on the branch `main` and get new versions with `docker/rat update` (step 7).
Questions and problems: https://github.com/rat-software/rat-software/issues

## Query sampler (optional)

The query sampler suggests search queries: from a few seed words it gets keyword ideas with their monthly
search volume from the Google Ads Keyword Planner. It needs access to the Google Ads API. Without it RAT works
as usual and does not offer the query sampler: the backend reports every few minutes whether the access is set
up, and the menu entry, the dashboard card and the hints appear only then (`docker/rat check` shows the state;
`QUERY_SAMPLER=on` or `off` in `docker/web.env` overrides it). Getting access takes a few days (Google checks
the application), the technical part about an hour:

1. **Google Ads manager account** (https://ads.google.com/home/tools/manager-accounts/) and, under it, a normal
   Google Ads account. No ads need to run.
2. **Developer token:** in the manager account, Admin > API Center. A new token has "test access", which only
   works with test accounts: apply for **Basic access** there (purpose: keyword research with the Keyword
   Planner for research).
3. **Google Cloud project** (https://console.cloud.google.com): enable the "Google Ads API". Set up the OAuth
   consent screen and set it to **"In production"** (in "Testing", Google stops the token after 7 days). Then
   Credentials > Create credentials > OAuth client ID > type **"Desktop app"**; download the JSON file.
4. **Refresh token, on your own computer** (Python 3 with `pip install google-auth-oauthlib`; port 8080 must be
   free):

   ```bash
   python rat-backend/query_sampler/generate_user_credentials.py --client_secrets_path=client_secret.json
   ```

   Open the address it shows, log in with the Google account that has access to the Google Ads account and
   allow access; the script then shows the refresh token.
5. **On the backend server:** fill in `docker/query_sampler.env` (created by `docker/rat setup`): the account
   id (`GOOGLE_ADS_CUSTOMER_ID`; the manager account's id in `GOOGLE_ADS_LOGIN_CUSTOMER_ID`), developer token,
   client id and secret from the JSON file, refresh token. Then `docker/rat restart`.
6. **Try it:** within a minute the menu shows "New Query Sampler". Create a query sampler study with one seed
   word; after a minute it has keyword ideas. If not: `/query_sampler/new` shows super admins what is missing,
   and `docker/rat logs backend` names a wrong setting.

The file holds secrets: it is not in Git (`chmod 600`); keep a copy in your password manager.

## Usage figures in a Google Sheet (optional)

`flask sync-analytics` writes the usage figures of the day before into a Google Sheet: registrations, logins,
new studies, participants, extension downloads, uploads, exports (the super admins' own use in separate
columns), the monthly unique users, a sheet with the definitions of the columns, and the e-mail addresses of the users who agreed to the newsletter (personal data: keep the sheet
private). Set it up once:

1. **Google Cloud project** (https://console.cloud.google.com): enable the "Google Sheets API" and the
   "Google Drive API".
2. IAM & Admin > Service accounts > **create a service account** (no roles needed); then its Keys > Add key >
   JSON: this downloads the key file.
3. **Create a Google Sheet** named `RAT Analytics Dashboard` (another name: `RAT_ANALYTICS_SHEET` in
   `docker/web.env`) and **share it with the service account's e-mail address** (`...@...iam.gserviceaccount.com`)
   as editor.
4. **Key file on the web server:** `docker/private/google-service-account.json`, e.g. with WinSCP or
   `scp key.json rat@<server>:rat-software/docker/private/google-service-account.json`, then
   `chmod 600 docker/private/google-service-account.json`. The folder is not in Git and not in the images.
5. **Once:** `docker/rat flask sync-analytics-full` (fills the sheet with the whole history and the column
   layout). Then every night by cron (`crontab -e` as the user rat):

   ```cron
   15 0 * * * cd ~/rat-software && docker/rat flask sync-analytics >> ~/rat-analytics.log 2>&1
   ```

Without the key file nothing is sent: a staging server or a copy for tests never writes into the sheet.

## 7. Day to day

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

**Usage figures in a Google Sheet (only the live server):** see
[Usage figures in a Google Sheet](#usage-figures-in-a-google-sheet-optional).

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
