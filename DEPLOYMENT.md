# Deployment: staging and live servers

RAT is updated from GitHub in two stages:

| Branch | Goes to | When |
|---|---|---|
| `staging` | the staging server (storage, frontend, export worker and backend on one machine, own database) | automatically after every push whose unit tests pass |
| `main` | the live frontend/storage server, then the live backend servers | after every push whose unit tests pass **and** someone approves the deployment in GitHub |

Changes reach `main` only through a pull request from `staging`. Nothing is copied to a server by hand any more.

```
feature work ──► staging ──(tests green)──► staging server   (try it out)
                    │
                    └─ pull request ──► main ──(tests green)──► waits for approval ──► live frontend ──► live backends
```

## How a deployment works

GitHub only logs in to a server with SSH and runs one command, naming the tested commit:

```bash
rat-deploy --branch main --ref <commit>
```

Everything else is done by `deploy/rat-deploy.sh` on the server (settings: `/etc/rat-deploy.conf`):

1. **Stops if files of the repository were changed on the server.** Nothing is overwritten; the message lists
   the files. (`.env`, `config/*.ini`, `google-ads.yaml` and the virtual environments are not part of the
   repository and are never touched.)
2. Fetches the branch and checks the commit out. The commit must be on that branch, and a server only accepts
   its own branch (`ALLOWED_BRANCH`): the staging server never gets `main` by mistake, the live servers never
   `staging`.
3. Continues with the script of the new version, so changes to the script apply at once.
4. Looks at what changed between the old and the new commit and handles only those parts:
   - **packages**: `pip install -r` only if that part's requirements file changed;
   - **database** (frontend servers): if `rat-frontend/migrations/` changed, a backup with `pg_dump` first
     (`BACKUP_DIR`, the newest `KEEP_BACKUPS` are kept), then `flask db upgrade`. `flask schema-check` must
     then report that the database matches the code, or the deployment stops;
   - **restarts** only of the services whose code changed: `rat-storage`; `rat-frontend` and
     `rat-export-worker`; `rat-backend`. A pure frontend change does not interrupt the scrapers.
5. Runs `flask check-setup` on the frontend server.

A failure turns the GitHub job red and the log says how to go back (next section). On live, the frontend
server is updated first, because it runs the database migration the new backend code may need; the backend
servers follow one after the other and the run stops at the first one that fails.

`rat-deploy --branch <branch> --ref <commit> --dry-run` on a server shows what would happen without changing
anything.

### Going back

```bash
rat-deploy --branch main --ref <old commit> --force
```

The old commit is in the log of the failed run ("Back to the old version: ..."). Database migrations are not
undone automatically: restore the backup from `BACKUP_DIR` if needed
(`pg_restore --clean --dbname=<database> <file>`, with the frontend and backends stopped). Afterwards revert the
faulty commit on `staging` and bring it to `main` again, so the branches show what is running.

### What is not automatic

These need a person on the server, as described in [UPGRADE.md](UPGRADE.md) for each update:

- new settings in `.env` or `config/*.ini` (the release notes in UPGRADE.md say which);
- nginx changes;
- new services (e.g. a new worker) and changes to the systemd files in `deploy/systemd/`;
- operating system packages (Chrome, PostgreSQL client for `pg_dump`).

When an update needs one of these, do it **before** approving the live deployment.

## One-time setup

The automatic deployment takes over **after** the live servers run a version that contains it: the update to
that version is done once by hand, as described in [UPGRADE.md](UPGRADE.md) (it has steps the script does not
do, e.g. new secrets in `.env`). Set up the staging server and GitHub before that, so the update can be tried
on staging first.

### 1. Staging server (new machine)

A small machine is enough. It runs everything (web and backend) with Docker and its **own, fresh database**:
no copy of the live data (no participants, no answers, no personal data on staging). Set it up as in
[docker/README.md](docker/README.md), steps 1-2, then:

```bash
cd ~/rat-software && git checkout staging
docker/rat setup all
nano docker/web.env           # RAT_SITE_ADDRESS=staging.rat-software.org, RAT_BASE_URL, test mailbox, reCAPTCHA
nano docker/backend.env       # RAT_JOB_SERVER=staging
docker/rat start
docker/rat add-user           # a test account; the example study comes from the dashboard
```

Give the staging server a name of its own: a DNS entry `staging.rat-software.org` pointing to its IP address
costs nothing and gives it HTTPS and working reCAPTCHA (add the name to the reCAPTCHA keys). With only an IP
address (`RAT_SITE_ADDRESS=:80`) it works too, but over plain http and without reCAPTCHA. Keep strangers out
of staging, e.g. with a password in front of it (Caddy `basic_auth` in `docker/Caddyfile`).

E-mail on staging: a test mailbox or your own address; the staging database only has test accounts.
`MAIL_SIMULATE` is for local tests only (check-setup fails on a server).

### 2. Live servers

Web server and backend servers with Docker: [docker/README.md](docker/README.md). Moving the existing
installation to a new server: [docker/MIGRATION.md](docker/MIGRATION.md).

### 3. Deployment access on every server

```bash
# settings of this server: MODE=docker, ROLE (the same as in "docker/rat setup"), ALLOWED_BRANCH, REPO_DIR
sudo cp deploy/rat-deploy.conf.example /etc/rat-deploy.conf && sudo nano /etc/rat-deploy.conf
# the command GitHub runs
sudo ln -sf /home/rat/rat-software/deploy/rat-deploy.sh /usr/local/bin/rat-deploy
```

The user `rat` is in the group `docker` (docker/README.md, step 1), so the deployment needs no `sudo`.

| Server | `ROLE` | `ALLOWED_BRANCH` |
|---|---|---|
| staging | `all` | `staging` |
| live web server (frontend, storage, database) | `web` | `main` |
| live backend servers | `backend` | `main` |

With Docker the deployment backs up the database (if the update brings a migration), rebuilds the images of
the new code and restarts only the containers whose image changed; the frontend container runs the migration
when it starts.

Live servers: `git status` in the checkout must be clean (the deployment refuses to run otherwise), and the
checkout must be on `main`. Try it once by hand: `rat-deploy --branch main --ref $(git rev-parse HEAD) --dry-run`.

**Without Docker** (`MODE=native`: virtual environments and systemd as in README.md): copy the unit files
from `deploy/systemd/` (and `rat-storage/rat-storage.service`, `rat-frontend/rat-export-worker.service`) to
`/etc/systemd/system/`, fill in the paths of the virtual environments in `/etc/rat-deploy.conf`, and let the
user restart the services without a password:
`sudo cp deploy/sudoers-rat-deploy.example /etc/sudoers.d/rat-deploy && sudo chmod 440 /etc/sudoers.d/rat-deploy && sudo visudo -cf /etc/sudoers.d/rat-deploy`.

### 4. SSH key for GitHub

On your own computer, one key pair per stage:

```bash
ssh-keygen -t ed25519 -N "" -C "rat-deploy-staging" -f rat_deploy_staging
ssh-keygen -t ed25519 -N "" -C "rat-deploy-production" -f rat_deploy_production
```

Put the `.pub` file into `~rat/.ssh/authorized_keys` on the servers of that stage, with this prefix, so the key
can do nothing but a deployment (no shell, no forwarding; `rat-deploy` accepts only
`rat-deploy --branch <staging|main> --ref <commit>`):

```
restrict,command="/usr/local/bin/rat-deploy" ssh-ed25519 AAAA... rat-deploy-production
```

The host keys for GitHub (`SSH_KNOWN_HOSTS`): `ssh-keyscan -t ed25519 <host>` for each server; compare the
fingerprint with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the server itself.

Delete the private key files from your computer once they are stored in GitHub.

### 5. GitHub

**Environments** (Settings → Environments):

- `staging`: deployment branches: only `staging`.
- `production`: deployment branches: only `main`; **required reviewers**: the people who may put an update
  live. Optionally "Prevent self-review".

**Environment secrets** (in the environment, not the repository: they are only available after the branch and
the approval rules are met):

| Environment | Secret | Content |
|---|---|---|
| staging | `SSH_PRIVATE_KEY` | private key `rat_deploy_staging` |
| staging | `SSH_KNOWN_HOSTS` | `ssh-keyscan` line of the staging server |
| staging | `STAGING_HOST`, `STAGING_USER` | address and user (`rat`) |
| production | `SSH_PRIVATE_KEY` | private key `rat_deploy_production` |
| production | `SSH_KNOWN_HOSTS` | `ssh-keyscan` lines of all live servers |
| production | `PROD_WEB_HOST` | live frontend/storage server |
| production | `PROD_BACKEND_HOSTS` | live backend servers, separated by spaces, in the order they are updated |
| production | `PROD_USER` | user on the live servers |

The repository is public: the workflow file contains no addresses, and GitHub hides secret values in the logs.

**Branch protection** (Settings → Branches) for `main`: require a pull request, require the status checks of
"Unit Tests", no direct pushes. For `staging`: require the status checks.

The workflow (`.github/workflows/deploy.yml`) starts when "Unit Tests" has finished for a push to `staging` or
`main`; it runs from the version on the default branch, so it only works once it is on `main`. "Run workflow"
on the Actions page deploys the newest commit of the chosen branch again (production still needs approval).

### 6. Securing the servers

GitHub's machines log in from changing addresses all over the internet, so SSH (port 22) has to be reachable
from everywhere. Rented servers (e.g. from Strato, Hetzner, Contabo, IONOS) usually have no firewall in front
of them either. Do the following on **every** server, in this order, so you do not lock yourself out.

#### Log in with a key instead of a password

A key pair has two parts: the **private key** stays on your computer (protect it with a passphrase), the
**public key** goes into `~/.ssh/authorized_keys` on the server. Whoever holds the private key can log in;
there is no password left to guess. Give every person their own key, so access can be removed per person.

On your own computer (Linux, macOS, or Windows PowerShell):

```bash
ssh-keygen -t ed25519 -C "your-name-laptop"
```

Copy the public key to the server (`user@server` is your account there):

```bash
# Linux / macOS
ssh-copy-id -i ~/.ssh/id_ed25519.pub user@server
```

```powershell
# Windows PowerShell
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh user@server "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

Open a **new** terminal and run `ssh user@server`: it must not ask for the server password (only for the
passphrase of your key). Repeat for every server and every person.

#### Switch off password logins

Keep one session open while you do this, so you can undo a mistake:

```bash
sudo tee /etc/ssh/sshd_config.d/10-hardening.conf >/dev/null <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
PermitRootLogin no
EOF
sudo sshd -t && sudo systemctl reload ssh
sudo sshd -T | grep -Ei 'passwordauthentication|kbdinteractive|permitrootlogin'    # all: no
```

The `10-` matters: some images ship `50-cloud-init.conf` with `PasswordAuthentication yes`, and for SSH the
first value read wins. Then log in once more from a **new** terminal before you close the old session.
`PermitRootLogin no` needs a normal user with `sudo`; create one first if you only had `root`.

#### Block repeated failed logins (fail2ban)

```bash
sudo apt install -y fail2ban
sudo tee /etc/fail2ban/jail.local >/dev/null <<'EOF'
[sshd]
enabled  = true
maxretry = 5
findtime = 10m
bantime  = 1h
ignoreip = 127.0.0.1/8 ::1
EOF
sudo systemctl enable --now fail2ban
sudo fail2ban-client status sshd
```

Add your own fixed address (or your institution's network) to `ignoreip`. GitHub is not blocked: it logs in
with a valid key, so it causes no failed attempts.

#### Open only the ports each server needs (ufw)

| Server | Open to everyone | Open only to the other RAT servers |
|---|---|---|
| frontend + storage | 22 (SSH), 80 and 443 (nginx) | 5432 (PostgreSQL), if the database runs here |
| backend servers | 22 (SSH) | nothing |
| staging | 22, 80, 443 | nothing (everything runs on the machine itself) |

The backend servers reach the storage service through nginx (443) and the database through 5432; they need
no open port of their own. Frontend, storage (5000, 5001) and the database stay bound to `127.0.0.1` or are
opened only for the addresses of the backend servers:

```bash
sudo apt install -y ufw
sudo ufw default deny incoming && sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp                         # frontend server and staging only
sudo ufw allow from <backend-1-address> to any port 5432 proto tcp      # database server only, per backend
sudo ufw enable && sudo ufw status verbose
```

Allow 22 **before** `ufw enable`, or the open session is cut off. For PostgreSQL, also list the backend
servers in `pg_hba.conf` (and `listen_addresses` in `postgresql.conf`) instead of allowing all addresses.

#### Security updates

```bash
sudo apt install -y unattended-upgrades && sudo dpkg-reconfigure -plow unattended-upgrades
```

#### The deploy keys

The keys for GitHub (step 4) have no passphrase, because GitHub has to use them unattended. That is why they
are restricted in `authorized_keys` (`restrict,command="/usr/local/bin/rat-deploy"`): whoever obtains one can
only start the deployment of a commit that is already on the branch, without a shell. Keep the private part
only in the GitHub environment secret and delete the file from your computer. To revoke a key, delete its line
in `authorized_keys` on every server and create a new one.

## Day to day

1. Work on a feature branch; open a pull request into `staging` (or push to `staging`).
2. Tests pass → the staging server is updated within minutes. Try it there (the test plan of the update).
3. Pull request `staging` → `main`. Tests pass → the deployment waits under Actions.
4. Do the manual steps of the update (UPGRADE.md) if there are any, then **approve**.
5. Watch the run: frontend server, then each backend server. Afterwards check the log page (`/admin/logs`)
   for errors.
