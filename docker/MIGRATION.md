# Moving an existing RAT to a new server (with Docker)

This guide moves a running RAT (installed directly on a server, with virtual environments and systemd) to a
**second, new server** that runs RAT with Docker. The old server keeps running until everything works on the
new one, so you can always go back. The domain stays the same; at the end its DNS entry points to the new
server.

Plan for two passes:

1. **Rehearsal** (any day, users notice nothing): copy the data, start RAT on the new server, test.
2. **Switch** (announced maintenance window, about 1-2 hours): stop the old server, copy what changed since,
   point the domain to the new server.

Commands marked **old** run on the old server, **new** on the new one. `tool.rat-software.org` stands for the
address of your RAT (it may be a subdomain; its DNS entry is wherever the domain's name servers are, which can be
another provider than the server, e.g. the host of the domain's website); adapt paths to your installation.

## 0. A few days before

- **Lower the TTL** of the domain's DNS entry (A record) to 300 seconds at your DNS provider. Then the switch
  takes effect within minutes instead of hours. Note the current IP address (to go back).
- **Disk:** the new server needs room for the database and the saved pages plus growth.
  **old:** `du -sh <storage folder>` (`STORAGE_FOLDER` in `rat-storage/.env`) and
  `sudo -u postgres psql -c "SELECT pg_size_pretty(pg_database_size('<database>'))"`.
- **Too little room for the saved pages?** RAT saved screenshots with JPEG quality 100 until 2026-12-10; stored
  again with quality 85 they take about a quarter (no visible difference). On the **old** server, with
  Python and Pillow (`pip install pillow`), from the folder `rat-storage` of a current RAT checkout:
  `python compact_storage.py <storage folder>` estimates it (changes nothing), `--yes` does it page by page
  (RAT can keep running; a page compacted once is skipped, so it can be stopped and started again). It
  changes the screenshots for good: run it only after a backup of the database, and once you are sure about it.
- **The new server:** prepared and RAT checked out as in [README.md](README.md), steps 1-2.

## 1. Collect the settings of the old server

**old:** from `rat-frontend/.env` write down (password manager, not e-mail):

| Old `.env` | Into `docker/web.env` | Why it matters |
|---|---|---|
| `SECRET_KEY` | `SECRET_KEY` | otherwise everybody is logged out (harmless) |
| `SECURITY_PASSWORD_SALT` (and `SECURITY_PASSWORD_SALT_PREVIOUS`, if set) | the same | **otherwise nobody can log in** |
| `LLM_SECRET_KEY` | `LLM_SECRET_KEY` | **otherwise the saved API keys of LLM tasks cannot be read** |
| `API_UPLOAD_KEY` | `API_UPLOAD_KEY` | the backends upload saved pages with it |
| mail values, `SECURITY_EMAIL_SENDER`, `RESEND_API_KEY` | the same | e-mails |
| `RECAPTCHA_PUBLIC_KEY`, `RECAPTCHA_PRIVATE_KEY` | the same | registration and login forms |

`google-service-account.json` (if it exists: the usage figures in Google Sheets, see README.md, "Usage figures in
Google Sheets") and the query sampler settings (`rat-backend/query_sampler/.env` or `google-ads.yaml` on a backend
server) are needed later too. Note the old server's cron jobs (`crontab -l`, `sudo crontab -l`).

## 2. Set up the new server

**new:**

```bash
cd ~/rat-software
docker/rat setup web
nano docker/web.env
```

Replace the generated `SECRET_KEY`, `SECURITY_PASSWORD_SALT`, `LLM_SECRET_KEY` and `API_UPLOAD_KEY` with the
old values (keep the generated `DB_PASSWORD`). For the rehearsal: `RAT_SITE_ADDRESS=:80` and
`RAT_BASE_URL=http://<new IP>` (or a test name such as `new.rat-software.org` with its own DNS entry and
HTTPS). Then:

```bash
docker/rat start
```

## 3. Copy the data (rehearsal)

**old:** a database dump:

```bash
pg_dump -Fc -h localhost -U <db user> -d <database> -f ~/rat_db.dump
```

**new:** fetch the dump, and copy the saved pages straight into RAT's storage volume with rsync (the new
server logs in to the old one with your SSH key; `-A` on `ssh` to the new server forwards it). rsync copies
everything the first time and later only what is new, which keeps the switch in step 5 short:

```bash
scp <user>@<old>:rat_db.dump ~/
sudo rsync -a --info=progress2 <user>@<old>:<storage folder>/ /var/lib/docker/volumes/rat-web_storage/_data/
sudo chown -R 1000:1000 /var/lib/docker/volumes/rat-web_storage/_data
docker/rat restore-db ~/rat_db.dump          # replaces the new, empty database (asks first)
docker/rat restart                            # the frontend brings the database to the current version
docker/rat check
```

(`sudo rsync` uses root's SSH settings; if it cannot log in to the old server, copy to `~/rat_storage/`
without sudo first, then `sudo rsync -a ~/rat_storage/ /var/lib/docker/volumes/rat-web_storage/_data/`.)

`restore-db` keeps the database it replaced as `rat_restore_old`; once everything works:
`docker/rat psql -c 'DROP DATABASE rat_restore_old'`. It stops the backend of this machine and ends all other
connections to the database; stop the backends on other servers first (`docker/rat stop` there).

A database of an old RAT version still has tables and columns that no code uses any more (for example
`monitoring`, `experiment`, `serp_job`, `result_ai_backup_2209`). They do no harm. To see them:
`docker/rat flask drop-old-tables`; after a backup, `docker/rat flask drop-old-tables --yes` removes them, in
one transaction. It never touches anything `app/models.py` uses.

## 4. Test (rehearsal)

In the browser at `http://<new IP>` (or the test name):

- log in with **your existing account** (shows that the salt is right);
- open an older study, a saved page (screenshot), the analysis page;
- start a small export and download it;
- an LLM task: "Test Connection" in the task dialog (shows that `LLM_SECRET_KEY` is right);
- `docker/rat logs` shows no errors.

Do not let participants or researchers use the new server yet: what is entered there now is overwritten by
the switch. Problems found here cost nothing; repeat steps 3 and 4 as often as needed.

## 5. The switch (maintenance window)

1. Announce the time to your users (e.g. a notice on the dashboard or an e-mail).
2. **old:** stop RAT, so nothing new is written any more:
   `sudo systemctl stop rat-frontend rat-export-worker` and on **each backend server**
   `sudo systemctl stop rat-backend`.
3. **old:** a final dump (`pg_dump`, as in step 3). **new:** fetch it, and run the same `rsync` as in step 3:
   now it copies only the pages saved since the rehearsal. Then `sudo chown` as in step 3.
4. **new:** `docker/rat restore-db ~/rat_db.dump`, then `docker/rat restart`.
5. **DNS:** point the A record of `tool.rat-software.org` to the new IP address.
6. **new:** in `docker/web.env`: `RAT_SITE_ADDRESS=tool.rat-software.org`, `RAT_BASE_URL=https://tool.rat-software.org`,
   `DB_BACKEND_HOSTS=<IP of backend 1> <IP of backend 2>`, `DB_PUBLISH=0.0.0.0:5432`; then `docker/rat restart`.
   As soon as the DNS entry has arrived (`ping tool.rat-software.org` shows the new IP), Caddy gets the HTTPS
   certificate by itself (a minute; `docker/rat logs caddy`).
7. **Backend servers:** set them up with Docker (README.md, step 4: `RAT_DB_HOST=tool.rat-software.org`,
   `RAT_STORAGE_URL=https://tool.rat-software.org/storage`) and start them. (Or, for now, keep their old
   installation and only change `config/config_db.ini` to the new database address and password and set
   `PGSSLMODE=require` for the service.)
8. **Check:** log in, `docker/rat check`, the log page (`/admin/logs`) shows lines of both backend servers,
   a small upload gets its pages saved.

## 6. Going back

If something essential does not work in the first hours: point the DNS entry back to the old IP and start
RAT on the old server again (`sudo systemctl start rat-frontend rat-export-worker`, backends:
`rat-backend`). What was entered on the new server in the meantime is missing on the old one, so decide
early. From the next day on, going back is no longer sensible: fix the new server instead.

## 7. Afterwards

- Set up the nightly backup away from the server (README.md, "Day to day") and **restore it once** on a test
  machine.
- Raise the DNS TTL again (e.g. 3600).
- Leave the old server untouched for a few weeks. Then reinstall it and use it as the staging server
  (`docker/rat setup all`, `staging.rat-software.org`, DEPLOYMENT.md).
