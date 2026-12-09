#!/usr/bin/env bash
# RAT deployment on one server (staging, live frontend/storage, live backend).
#
#   rat-deploy --branch staging --ref <commit>      bring this server to <commit> of the branch
#   rat-deploy --branch main --ref <commit> --dry-run   only say what would happen
#
# Called by .github/workflows/deploy.yml over SSH (see DEPLOYMENT.md), or by hand on the server.
# Settings: /etc/rat-deploy.conf (example: deploy/rat-deploy.conf.example). What this server runs (ROLE):
#   all      staging: storage, frontend + export worker, backend on one machine
#   web      live frontend + export worker + storage
#   backend  live backend (scraper, classifier, query sampler)
#
# Steps:
#   1. stop if tracked files were changed on the server (nothing is overwritten)
#   2. fetch the branch; the commit must be on it; check it out
#   3. continue with the script of the NEW version (so changes to this script apply at once)
#   4. per changed part: install packages if its requirements changed
#   5. frontend: if migrations changed, back up the database (pg_dump), then flask db upgrade + schema-check
#   6. restart only the services whose code changed; check-setup on the frontend
# Any failure stops the script with an error (the GitHub job turns red) and says how to go back.
set -euo pipefail

CONF="${RAT_DEPLOY_CONF:-/etc/rat-deploy.conf}"
SYSTEMCTL="${SYSTEMCTL:-/usr/bin/systemctl}"

say()  { printf '%s  %s\n' "$(date '+%H:%M:%S')" "$*"; }
die()  { say "STOP: $*" >&2; exit 1; }

BRANCH=""; REF=""; DRY_RUN=0; CONTINUE_FROM=""; FORCE=0
# Started as the forced command of the deploy key (authorized_keys: command="/usr/local/bin/rat-deploy"):
# the command GitHub sent is in SSH_ORIGINAL_COMMAND. Only exactly this form is accepted, nothing else runs.
if [ $# -eq 0 ] && [ -n "${SSH_ORIGINAL_COMMAND:-}" ]; then
  [[ "$SSH_ORIGINAL_COMMAND" =~ ^rat-deploy\ --branch\ (staging|main)\ --ref\ ([0-9a-f]{40})$ ]] \
    || die "refused: this key may only run 'rat-deploy --branch <staging|main> --ref <commit>'"
  set -- --branch "${BASH_REMATCH[1]}" --ref "${BASH_REMATCH[2]}"
fi
while [ $# -gt 0 ]; do
  case "$1" in
    --branch) BRANCH="$2"; shift 2 ;;
    --ref) REF="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --force) FORCE=1; shift ;;                      # restart and migrate even if the commit did not change
    --continue-from) CONTINUE_FROM="$2"; shift 2 ;; # internal: step 3 (old commit)
    *) die "unknown argument: $1" ;;
  esac
done

[ -r "$CONF" ] || die "settings file $CONF missing (copy deploy/rat-deploy.conf.example)"
# shellcheck source=/dev/null
. "$CONF"
: "${REPO_DIR:?REPO_DIR missing in $CONF}"
: "${ROLE:?ROLE missing in $CONF (all, web or backend)}"
: "${ALLOWED_BRANCH:?ALLOWED_BRANCH missing in $CONF (staging or main)}"
case "$ROLE" in all|web|backend) ;; *) die "ROLE must be all, web or backend (is: $ROLE)" ;; esac
case "${MODE:-native}" in native|docker) ;; *) die "MODE must be native or docker (is: $MODE)" ;; esac
[ "$ROLE" = backend ] || [ "${MODE:-native}" = docker ] || : "${FRONTEND_VENV:?FRONTEND_VENV missing in $CONF}"
[ -n "$BRANCH" ] || die "--branch missing"
[ -n "$REF" ] || die "--ref missing (the commit to deploy)"
# a server deploys only its own branch: the staging server never gets main by mistake, and live never staging
[ "$BRANCH" = "$ALLOWED_BRANCH" ] || die "this server deploys only '$ALLOWED_BRANCH', not '$BRANCH'"
[[ "$REF" =~ ^[0-9a-f]{7,40}$ ]] || die "--ref must be a commit id"

FRONTEND_SERVICE="${FRONTEND_SERVICE:-rat-frontend}"
EXPORT_SERVICE="${EXPORT_SERVICE:-rat-export-worker}"
STORAGE_SERVICE="${STORAGE_SERVICE:-rat-storage}"
BACKEND_SERVICE="${BACKEND_SERVICE:-rat-backend}"
KEEP_BACKUPS="${KEEP_BACKUPS:-10}"

run() {                                  # a command that changes something; only shown with --dry-run
  if [ "$DRY_RUN" = 1 ]; then say "would run: $*"; else "$@"; fi
}
restart() { say "restarting $1"; run sudo -n "$SYSTEMCTL" restart "$1"; }

cd "$REPO_DIR"

# ---------------------------------------------------------------- steps 1-3: the code
if [ -z "$CONTINUE_FROM" ]; then
  exec 9>"${LOCK_FILE:-/tmp/rat-deploy.lock}"
  flock -n 9 || die "another deployment is running on this server"

  dirty="$(git status --porcelain --untracked-files=no)"
  if [ -n "$dirty" ]; then
    printf '%s\n' "$dirty" >&2
    die "files of the repository were changed on this server (list above). Nothing was changed.
       Take the changes into the repository, or save them and run: git checkout -- <file>"
  fi

  old="$(git rev-parse HEAD)"
  say "fetching $BRANCH"
  git fetch --quiet origin "$BRANCH"
  git cat-file -e "$REF^{commit}" 2>/dev/null || die "commit $REF not found after fetching $BRANCH"
  git merge-base --is-ancestor "$REF" "origin/$BRANCH" || die "commit $REF is not on $BRANCH"
  new="$(git rev-parse "$REF^{commit}")"

  if [ "$old" = "$new" ] && [ "$FORCE" = 0 ]; then
    say "already at $new: nothing to do"
    exit 0
  fi
  if [ "$DRY_RUN" = 1 ]; then
    say "would check out $new (now $old)"
    exec bash <(git show "$new:deploy/rat-deploy.sh") --branch "$BRANCH" --ref "$new" --dry-run \
         --continue-from "$old" $([ "$FORCE" = 1 ] && echo --force)
  fi
  say "checking out $new (was $old)"
  git checkout --quiet -B "$BRANCH" "$new"
  # step 3: the rest with the script of the new version (the lock stays open: fd 9 is inherited)
  exec bash "$REPO_DIR/deploy/rat-deploy.sh" --branch "$BRANCH" --ref "$new" --continue-from "$old" \
       $([ "$FORCE" = 1 ] && echo --force)
fi

old="$CONTINUE_FROM"
new="$(git rev-parse "$REF^{commit}")"
# on any stop from here on (an error or die): say how to go back (not in a dry run: nothing was changed)
trap 'rc=$?; if [ "$rc" != 0 ] && [ "$DRY_RUN" = 0 ]; then say "FAILED. The code is at $new, but not every service was restarted.
       Back to the old version: rat-deploy --branch $BRANCH --ref $old --force
       (restore the database from ${BACKUP_DIR:-BACKUP_DIR} if a migration ran)" >&2; fi' EXIT

changed="$(git diff --name-only "$old" "$new")"
# going back to an older commit: its code does not know the newer migrations, so "db upgrade" would fail;
# the database keeps its schema (newer columns do no harm), or is restored from a backup by hand
backwards=0
if [ "$old" != "$new" ] && git merge-base --is-ancestor "$new" "$old"; then backwards=1; fi
touches() { [ "$FORCE" = 1 ] || grep -qE "$1" <<<"$changed"; }

# ---------------------------------------------------------------- Docker (MODE=docker, see docker/README.md)
# The images are rebuilt from the checked-out code; Docker restarts only the containers whose image changed.
if [ "${MODE:-native}" = docker ]; then
  if [ "$ROLE" != backend ] && [ "$backwards" = 0 ] && touches '^rat-frontend/migrations/'; then
    say "database backup before the migration"
    run "$REPO_DIR/docker/rat" backup-db
  fi
  if [ "$backwards" = 1 ]; then
    say "going back to an older version: no database migration (restore a backup from docker/backups by hand
       if the old version needs the old schema)"
    run "$REPO_DIR/docker/rat" rebuild --no-migrate
  else
    run "$REPO_DIR/docker/rat" rebuild
  fi
  trap - EXIT
  if [ "$ROLE" != backend ] && [ "$DRY_RUN" = 0 ]; then
    say "check-setup"
    "$REPO_DIR/docker/rat" check || die "check-setup reports a problem (FAIL above); the new version is running"
  fi
  say "done: $BRANCH at ${new:0:12}"
  exit 0
fi

part_frontend=0; part_storage=0; part_backend=0
if [ "$ROLE" != backend ]; then
  touches '^rat-frontend/' && part_frontend=1
  touches '^rat-storage/' && part_storage=1
fi
if [ "$ROLE" != web ]; then
  touches '^rat-backend/' && part_backend=1
fi
say "changed parts: frontend=$part_frontend storage=$part_storage backend=$part_backend (role $ROLE)"

pip_install() {                          # venv, requirements file
  local venv="$1" req="$2"
  [ -f "$req" ] || return 0
  [ -x "$venv/bin/pip" ] || die "no virtual environment at $venv (see $CONF)"
  if touches "^${req//./\\.}\$"; then
    say "installing packages: $req"
    run "$venv/bin/pip" install --quiet -r "$req"
  fi
}

# ---------------------------------------------------------------- storage
if [ "$part_storage" = 1 ]; then
  pip_install "${STORAGE_VENV:?STORAGE_VENV missing}" rat-storage/requirements.txt
  restart "$STORAGE_SERVICE"
fi

# ---------------------------------------------------------------- frontend (+ database)
if [ "$part_frontend" = 1 ]; then
  : "${FRONTEND_VENV:?FRONTEND_VENV missing}"
  pip_install "$FRONTEND_VENV" rat-frontend/requirements.txt
  flask() { (cd "$REPO_DIR/rat-frontend" && "$FRONTEND_VENV/bin/flask" --app app "$@"); }

  if [ "$backwards" = 1 ]; then
    say "going back to an older version: no database migration (the schema stays; restore a backup from
       ${BACKUP_DIR:-BACKUP_DIR} by hand if the old version needs the old schema)"
  elif touches '^rat-frontend/migrations/'; then
    : "${BACKUP_DIR:?BACKUP_DIR missing: needed for the backup before a migration}"
    run mkdir -p "$BACKUP_DIR"
    dump="$BACKUP_DIR/rat_before_${new:0:12}_$(date +%Y-%m-%d_%H%M).dump"
    say "database backup before the migration: $dump"
    # the connection (rat-frontend/.env) goes to pg_dump in its environment: never printed, never an argument
    if [ "$DRY_RUN" = 1 ]; then
      say "would run: pg_dump into $dump (database of rat-frontend/.env)"
    else
      (cd "$REPO_DIR/rat-frontend" && RAT_PG_DUMP="${PG_DUMP:-pg_dump}" \
         "$FRONTEND_VENV/bin/python" "$REPO_DIR/deploy/db_backup.py" "$dump") \
        || die "database backup failed: no migration was run"
      [ -s "$dump" ] || die "database backup is empty: no migration was run"
    fi
    # keep the newest backups only
    { ls -1t "$BACKUP_DIR"/rat_before_*.dump 2>/dev/null || true; } | tail -n +"$((KEEP_BACKUPS + 1))" |
      while read -r f; do run rm -f -- "$f"; done
    say "database migration"
    run flask db upgrade
  fi
  if [ "$DRY_RUN" = 0 ]; then
    check="$(flask schema-check)"
    printf '%s\n' "$check"
    grep -q "The database matches app/models.py." <<<"$check" || die "database does not match the code (see above)"
  fi
  restart "$FRONTEND_SERVICE"
  restart "$EXPORT_SERVICE"
fi

# ---------------------------------------------------------------- backend
if [ "$part_backend" = 1 ]; then
  : "${BACKEND_VENV:?BACKEND_VENV missing}"
  for req in rat-backend/requirements.txt rat-backend/sources/requirements_rat_sources.txt \
             rat-backend/classifier/requirements.txt rat-backend/query_sampler/requirements_rat_query_sampler.txt; do
    pip_install "$BACKEND_VENV" "$req"
  done
  # the scraper's running pages are given back to the queue when it starts again (sources and classifier reset)
  restart "$BACKEND_SERVICE"
fi

# ---------------------------------------------------------------- check
trap - EXIT
if [ "$ROLE" != backend ] && [ "$DRY_RUN" = 0 ]; then
  say "check-setup"
  (cd "$REPO_DIR/rat-frontend" && "$FRONTEND_VENV/bin/flask" --app app check-setup) \
    || die "check-setup reports a problem (FAIL above); the new version is running"
fi
say "done: $BRANCH at ${new:0:12}"
