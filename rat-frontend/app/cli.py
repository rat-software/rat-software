"""
Command line helpers for the RAT database schema.

    flask --app app schema-check          # report tables/columns missing in the database
    flask --app app schema-check --fix    # create missing tables and add missing columns
    flask --app app check-setup           # check the installation after an update (UPGRADE.md)
    flask --app app drop-old-tables       # show the tables and columns of old RAT versions (--yes removes them)
    flask --app app page-retention        # when saved pages / screenshots are removed (STORAGE_RETENTION_MONTHS ...)

Use this once on databases that were created or updated before the
migrations were versioned (see README, "Database migrations"). Afterwards
`flask db upgrade` keeps the schema current.
"""
import click
from sqlalchemy import func, inspect, text

from . import app, db
from . import models  # noqa: F401  (registers all tables in db.metadata)


def _missing(insp):
    existing = set(insp.get_table_names())
    tables, columns = [], []
    for name, table in sorted(db.metadata.tables.items()):
        if name not in existing:
            tables.append(table)
            continue
        present = {c["name"] for c in insp.get_columns(name)}
        columns += [(table, c) for c in table.columns if c.name not in present]
    return tables, columns


def _default_sql(column, dialect):
    """SQL DEFAULT for a column, taken from server_default or a scalar Python default."""
    if column.server_default is not None:
        arg = column.server_default.arg
        return arg.compile(dialect=dialect) if hasattr(arg, "compile") else f"'{arg}'"
    default = getattr(column.default, "arg", None)
    if isinstance(default, bool):
        return "true" if default else "false"
    if isinstance(default, (int, float)):
        return str(default)
    if isinstance(default, str):
        return "'" + default.replace("'", "''") + "'"
    return None


@app.cli.command("delete-study")
@click.argument("study_id", type=int)
@click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
def delete_study_command(study_id, yes):
    """Delete a study completely (data, participants, sources, files)."""
    from .models import Study
    from .utils.study_deletion import delete_study_completely
    study = db.session.get(Study, study_id)
    if study is None:
        raise click.ClickException(f"No study with id {study_id}.")
    if not yes:
        click.confirm(f"Delete study {study_id} '{study.name}' and all its data permanently?", abort=True)
    db.session.close()
    stats = delete_study_completely(app, db, study_id)
    for key, value in stats.items():
        click.echo(f"{key:22} {value}")


# Tables and columns of old RAT versions that no code uses any more (found in a live database of 2026, which
# came from such a version). drop-old-tables removes them; nothing else is ever touched.
OLD_TABLES = ('content', 'country_monitoring', 'dummy_table', 'evaluation', 'experiment', 'group', 'language',
              'language_study', 'monitoring', 'provider', 'questiontemplate', 'reporting', 'result_ai_backup_2209',
              'result_ai_source_backup_2209', 'serp_job', 'statistic', 'study_task', 'studytype', 'task')
OLD_COLUMNS = (('query', 'monitoring'), ('result', 'monitoring'), ('question', 'question_template'),
               ('study', 'studytype'))


def _old_schema(insp):
    """The old tables (with their row counts) and old columns this database still has."""
    existing = set(insp.get_table_names())
    tables = [t for t in OLD_TABLES if t in existing]
    columns = [(t, c) for t, c in OLD_COLUMNS
               if t in existing and c in {col['name'] for col in insp.get_columns(t)}]
    return tables, columns


@app.cli.command("drop-old-tables")
@click.option("--yes", is_flag=True, help="Remove them (without it, only show what would be removed).")
def drop_old_tables(yes):
    """Remove the tables and columns of old RAT versions (make a backup first)."""
    used = set(db.metadata.tables)
    model_columns = {(t.name, c.name) for t in db.metadata.tables.values() for c in t.columns}
    # never anything the current code uses, even if the lists above were edited by mistake
    clash = [t for t in OLD_TABLES if t in used] + [f'{t}.{c}' for t, c in OLD_COLUMNS if (t, c) in model_columns]
    if clash:
        raise click.ClickException(f"refused: still used by app/models.py: {', '.join(clash)}")
    tables, columns = _old_schema(inspect(db.engine))
    if not tables and not columns:
        click.echo("No tables or columns of old RAT versions in this database.")
        return
    with db.engine.connect() as conn:
        for t in tables:
            rows = conn.execute(text(f'SELECT count(*) FROM "{t}"')).scalar()
            click.echo(f"old table:  {t} ({rows} rows)")
        for t, c in columns:
            filled = conn.execute(text(f'SELECT count("{c}") FROM "{t}"')).scalar()
            click.echo(f"old column: {t}.{c} ({filled} values)")
    if not yes:
        click.echo("\nNothing changed. Make a backup, then run again with --yes to remove them.")
        return
    # one transaction: everything or nothing. The columns first (they hold the links to the old tables).
    cascade = ' CASCADE' if db.engine.dialect.name == 'postgresql' else ''   # links between the old tables
    if_exists = ' IF EXISTS' if db.engine.dialect.name == 'postgresql' else ''
    with db.engine.begin() as conn:
        for t, c in columns:
            conn.execute(text(f'ALTER TABLE "{t}" DROP COLUMN{if_exists} "{c}"'))
        for t in tables:
            conn.execute(text(f'DROP TABLE IF EXISTS "{t}"{cascade}'))
    click.echo(f"\nRemoved {len(tables)} table(s) and {len(columns)} column(s) of old RAT versions.")


@app.cli.command("schema-check")
@click.option("--fix", is_flag=True, help="Create missing tables and add missing columns.")
def schema_check(fix):
    """Compare the database with app/models.py."""
    engine = db.engine
    dialect = engine.dialect
    tables, columns = _missing(inspect(engine))

    if not tables and not columns:
        click.echo("The database matches app/models.py.")
        return

    for t in tables:
        click.echo(f"missing table:  {t.name}")
    for t, c in columns:
        click.echo(f"missing column: {t.name}.{c.name} ({c.type.compile(dialect=dialect)})")

    if not fix:
        click.echo("\nRun again with --fix to add them.")
        return

    with engine.begin() as conn:
        for t in tables:
            t.create(bind=conn, checkfirst=True)  # includes the table's indexes
            click.echo(f"created table {t.name}")
        for t, c in columns:
            col_type = c.type.compile(dialect=dialect)
            default = _default_sql(c, dialect)
            sql = f'ALTER TABLE "{t.name}" ADD COLUMN IF NOT EXISTS "{c.name}" {col_type}'
            if default is not None:
                sql += f" DEFAULT {default}"
            if not c.nullable and default is not None:
                sql += " NOT NULL"
            elif not c.nullable:
                click.echo(f"note: {t.name}.{c.name} is added as NULL-able (no default to fill existing rows)")
            conn.execute(text(sql))
            click.echo(f"added column {t.name}.{c.name}")
    click.echo("Done. Next: flask --app app db upgrade")


@app.cli.command("classifier-register")
@click.argument("names", nargs=-1)
@click.option("--all", "all_", is_flag=True, help="All classifier folders with a classifier.json.")
@click.option("--dir", "base", default=None, help="Folder of the classifiers (default: rat-backend/classifier/classifiers "
              "of this checkout, or CLASSIFIERS_DIR).")
@click.option("--dry-run", is_flag=True, help="Only show what would change.")
@click.option("--prune", is_flag=True, help="Also remove result types that are linked but not in classifier.json.")
@click.option("--write-json", is_flag=True, help="Write classifier.json from the database (to describe a classifier "
              "that is already registered); an existing file is kept.")
def classifier_register_command(names, all_, base, dry_run, prune, write_json):
    """
    Register classifiers in the database from their folder: the row in classifier and the result types it works on
    (classifier_resulttype), both from <folder>/classifier.json. Safe to run again: only what is missing or
    different changes. Example: flask --app app classifier-register affiliate_links  (or --all)
    """
    import json as _json
    import os as _os
    from .utils import classifier_registry as reg
    base = base or reg.default_dir()
    if not _os.path.isdir(base):
        raise click.ClickException(f"No classifier folder {base} (use --dir or CLASSIFIERS_DIR).")
    if not names and not all_:
        raise click.ClickException("Name one or more classifiers (folder names) or use --all.")
    if write_json:
        for name in names:
            path = _os.path.join(base, name, reg.MANIFEST)
            if _os.path.exists(path):
                click.echo(f"{name}: {reg.MANIFEST} exists, kept")
                continue
            data = reg.manifest_from_db(db.session, name)
            open(path, "w", encoding="utf-8").write(_json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            click.echo(f"{name}: wrote {path}")
        return
    failed = False
    for folder in reg.folders(base, None if all_ else names):
        try:
            manifest = reg.read_manifest(folder)
            if not manifest["register"]:
                click.echo(f"{manifest['name']}: skipped (\"register\": false)")
                continue
            changes = reg.plan(db.session, manifest, prune) if dry_run else reg.apply(db.session, manifest, prune)
        except reg.ManifestError as e:
            click.echo(f"ERROR {e}", err=True)
            failed = True
            continue
        done = [c for c in changes if c[0] != "extra"]
        click.echo(f"{manifest['name']}: " + ("up to date" if not done else
                                              ("would " if dry_run else "") + "; ".join(t for _, t in done)))
        for kind, t in changes:
            if kind == "extra":
                click.echo(f"  note: {t}")
    if all_:
        for name in reg.without_manifest(base):
            click.echo(f"{name}: no {reg.MANIFEST} (not registered by --all)")
    if dry_run:
        db.session.rollback()
        click.echo("Dry run: nothing changed.")
    else:
        db.session.commit()
    if failed:
        raise SystemExit(1)


@app.cli.command("reclassify")
@click.argument("study_id", type=int)
@click.option("--classifier", "classifier_name", default=None,
              help="Only this classifier (name, e.g. seo_score); default: all classifiers of the study.")
@click.option("--older-than", "older_than", default=None,
              help="Only results computed with an older score version than this (e.g. 2); NULL counts as 1.")
@click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
def reclassify_command(study_id, classifier_name, older_than, yes):
    """
    Remove classifier results (and their indicators) of a study so the classifiers compute them
    again, e.g. with corrected scoring rules (SEO / GEO score version 2):

        flask --app app reclassify 12 --classifier seo_score --older-than 2
    """
    from .models import Classifier, ClassifierIndicator, ClassifierResult, Study
    if db.session.get(Study, study_id) is None:
        raise click.ClickException(f"Study {study_id} not found.")
    from .views.analysis_func import classifier_rows_of_study
    # rows with their own study column and rows that only point to a result of the study
    results = db.session.query(ClassifierResult).filter(
        ClassifierResult.id.in_(classifier_rows_of_study(ClassifierResult, study_id)))
    indicators = db.session.query(ClassifierIndicator).filter(
        ClassifierIndicator.id.in_(classifier_rows_of_study(ClassifierIndicator, study_id)))
    if classifier_name:
        clf = db.session.query(Classifier).filter(Classifier.name == classifier_name).first()
        if clf is None:
            raise click.ClickException(f"Classifier '{classifier_name}' not found.")
        results = results.filter(ClassifierResult.classifier_id == clf.id)
        indicators = indicators.filter(ClassifierIndicator.classifier_id == clf.id)
    if older_than:
        old = results.filter(db.func.coalesce(ClassifierResult.version, '1') < str(older_than))
        targets = [(r.classifier_id, r.result_id, r.result_ai_id, r.result_chatbot_id, r.result_ai_source_id,
                    r.result_image_id) for r in old]
        results = old
    count = results.count()
    if count == 0:
        click.echo("Nothing to recompute.")
        return
    if not yes:
        click.confirm(f"Remove {count} classifier result(s) of study {study_id} so they are computed again?", abort=True)
    if older_than:
        for clf_id, r, rai, rc, ras, ri in targets:
            ind = db.session.query(ClassifierIndicator).filter(ClassifierIndicator.classifier_id == clf_id)
            for column, value in ((ClassifierIndicator.result_id, r), (ClassifierIndicator.result_ai_id, rai),
                                  (ClassifierIndicator.result_chatbot_id, rc),
                                  (ClassifierIndicator.result_ai_source_id, ras),
                                  (ClassifierIndicator.result_image_id, ri)):
                if value is not None:
                    ind.filter(column == value).delete(synchronize_session=False)
    else:
        indicators.delete(synchronize_session=False)
    results.delete(synchronize_session=False)
    db.session.commit()
    click.echo(f"Removed {count} classifier result(s); the classifiers will compute them again.")


# ---------------------------------------------------------------------------
# check-setup: run after an update (see UPGRADE.md)
# ---------------------------------------------------------------------------

PLACEHOLDER_STORAGE_KEYS = ('', 'your_api_key', 'your_api_key_here', 'test_api')


OPERATOR_SETTINGS = ('RAT_PRIVACY_URL', 'RAT_IMPRINT_URL', 'RAT_CONTACT_URL', 'RAT_CONTACT_EMAIL')


def _operator_check(base_url):
    """(status, topic, message) for the operator settings: a server outside rat-software.org (and not a local
    test) that still uses the RAT project's privacy policy, legal notice or contact address gets a warning."""
    from urllib.parse import urlparse

    host = (urlparse(base_url or '').hostname or '').lower()
    ours = host == 'rat-software.org' or host.endswith('.rat-software.org')
    local = host in ('', 'localhost', '127.0.0.1')
    defaults = [k for k in OPERATOR_SETTINGS if 'rat-software.org' in str(app.config.get(k) or '')]
    if not defaults or ours or local:
        return 'ok', 'operator', f'contact: {app.config.get("RAT_CONTACT_EMAIL")}, privacy policy: ' \
                                 f'{app.config.get("RAT_PRIVACY_URL")}'
    return 'warn', 'operator', (f'{", ".join(defaults)} still point to the RAT project (rat-software.org), but this '
                                f'server is {host}: set your own privacy policy, legal notice and contact address '
                                f'in docker/web.env (users and participants of your RAT see them)')


def _llm_key_check():
    """(status, topic, message): studies whose LLM tasks have a stored key that is not usable (app/utils/llm_keys.py)."""
    import json as _json

    from .models import Study
    from .utils.llm_keys import key_state
    bad = {}
    for sid, raw in db.session.query(Study.id, Study.llm_classifiers_json).filter(
            Study.llm_classifiers_json.isnot(None)).all():
        try:
            tasks = _json.loads(raw) if raw else []
        except ValueError:
            continue
        for t in tasks if isinstance(tasks, list) else []:
            if isinstance(t, dict) and t.get('api_key'):
                state = key_state(t.get('api_key'))[0]
                if state in ('broken', 'undecryptable'):
                    bad.setdefault(state, set()).add(sid)
    if not bad:
        return 'ok', 'llm keys', 'the stored API keys of the LLM tasks can be read'
    parts = []
    if bad.get('broken'):
        parts.append('a placeholder instead of the key (error of an older version) in study ' +
                     ', '.join(map(str, sorted(bad['broken']))))
    if bad.get('undecryptable'):
        parts.append('not readable with this LLM_SECRET_KEY in study ' +
                     ', '.join(map(str, sorted(bad['undecryptable']))))
    return 'warn', 'llm keys', ('; '.join(parts) + ': these LLM tasks cannot run; the researchers enter the key '
                                'again (task dialog, then save the study settings)')


def _check_results(mail_to=None, timeout=10):
    """List of (status, topic, message); status is 'ok', 'warn' or 'fail'."""
    import json
    import os
    import shutil
    import subprocess
    import zipfile
    from datetime import datetime, timedelta

    import requests

    out = []

    def add(status, topic, message):
        out.append((status, topic, message))

    # secrets: the app does not start with missing or placeholder values (app/__init__.py)
    add('ok', 'secrets', 'SECRET_KEY and SECURITY_PASSWORD_SALT are set')
    if app.config.get('SECURITY_PASSWORD_SALT_PREVIOUS'):
        add('warn', 'secrets', 'SECURITY_PASSWORD_SALT_PREVIOUS is set: passwords move to the new salt at login; '
                               'remove it once all users have logged in (UPGRADE.md)')

    # database schema
    try:
        from alembic.script import ScriptDirectory
        config = app.extensions['migrate'].migrate.get_config(
            os.path.join(os.path.dirname(app.root_path), 'migrations'))
        heads = set(ScriptDirectory.from_config(config).get_heads())
        db.session.execute(text('SELECT 1'))       # connection problems are reported once, below
        try:
            current = {r[0] for r in db.session.execute(text('SELECT version_num FROM alembic_version'))}
        except Exception:  # noqa: BLE001  (no alembic_version table yet)
            db.session.rollback()
            current = set()
        if current == heads:
            add('ok', 'database', f"schema version {', '.join(sorted(current))} (current)")
        elif not current:
            add('fail', 'database', 'no migration version recorded: run  flask --app app db upgrade')
        else:
            add('fail', 'database', f"schema version {', '.join(sorted(current))}, expected "
                                    f"{', '.join(sorted(heads))}: run  flask --app app db upgrade")
        tables, columns = _missing(inspect(db.engine))
        if tables or columns:
            names = [t.name for t in tables] + [f'{t.name}.{c.name}' for t, c in columns]
            add('fail', 'database', 'missing in the database: ' + ', '.join(names[:12]) +
                (' ...' if len(names) > 12 else ''))
    except Exception as e:  # noqa: BLE001
        db.session.rollback()
        add('fail', 'database', f'not reachable or not readable: {str(e).splitlines()[0][:300]}')

    # export folder
    folder = app.config.get('EXPORT_FOLDER')
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, '.rat_write_test')
        with open(probe, 'w') as f:
            f.write('ok')
        os.remove(probe)
        free_mb = shutil.disk_usage(folder).free // (1024 * 1024)
        need = app.config.get('EXPORT_MIN_FREE_MB', 1024)
        add('ok' if free_mb >= need else 'warn', 'exports',
            f'{folder} is writable, {free_mb} MB free' + ('' if free_mb >= need else f' (exports need {need} MB)'))
    except OSError as e:
        add('fail', 'exports', f'export folder {folder} is not writable: {e}')

    # export worker: queued exports that nobody picked up
    try:
        from .models import ExportJob
        limit = datetime.utcnow() - timedelta(minutes=5)
        waiting = ExportJob.query.filter(ExportJob.status == 'queued', ExportJob.created_at < limit).count()
        if waiting:
            add('fail', 'export worker', f'{waiting} export(s) waiting for more than 5 minutes: '
                                         'is rat-export-worker.service running?')
        elif shutil.which('systemctl'):
            state = subprocess.run(['systemctl', 'is-active', 'rat-export-worker'], capture_output=True,
                                   text=True).stdout.strip()
            add('ok' if state == 'active' else 'warn', 'export worker',
                f'rat-export-worker.service: {state or "unknown"}')
        else:
            add('ok', 'export worker', 'no waiting exports (service state not checked: no systemctl)')
    except Exception as e:  # noqa: BLE001
        db.session.rollback()
        add('warn', 'export worker', f'could not check: {str(e).splitlines()[0][:300]}')

    # link in the export e-mail
    base = app.config.get('RAT_BASE_URL') or ''
    if base:
        add('ok' if base.startswith('https://') else 'warn', 'mail link', f'RAT_BASE_URL = {base}')
    else:
        add('warn', 'mail link', 'RAT_BASE_URL and SERVER_NAME are empty: the export e-mail has no link')

    # who runs this RAT: another institution's server must not send its users to the RAT project's privacy
    # policy and legal notice, nor the contact form and feedback to the RAT project
    add(*_operator_check(base))

    # API keys of the LLM tasks: the placeholder of an old bug, or keys this LLM_SECRET_KEY cannot read
    add(*_llm_key_check())

    # query sampler: offered only while a backend reports Google Ads access (app/utils/services.py)
    from .utils.services import query_sampler_state
    available, detail = query_sampler_state()
    add('ok', 'query sampler', ('offered: ' if available else 'not offered (optional; docker/README.md, "Query sampler"): ') + detail)

    # central log in the database: which servers wrote into it in the last 24 hours
    try:
        from .models import LogEntry
        since = datetime.utcnow() - timedelta(hours=24)
        servers = db.session.query(LogEntry.server, LogEntry.source, func.count()).filter(
            LogEntry.logged_at >= since).group_by(LogEntry.server, LogEntry.source).all()
        if servers:
            add('ok', 'central log', 'lines in the last 24 h: ' + ', '.join(
                f'{server or "?"} ({source}) {n}' for server, source, n in sorted(servers)))
        else:
            add('warn', 'central log', 'no lines in the last 24 h in the table log_entry: the processes do not write '
                'into the database yet (restart them after the update; RAT_DB_LOG / db_log must not be false)')
    except Exception as e:
        db.session.rollback()
        add('warn', 'central log', f'table log_entry not readable: {str(e).splitlines()[0][:200]}')

    # reCAPTCHA switched off: fine for a local test, never on a server
    if app.config.get('RECAPTCHA_DISABLED'):
        from urllib.parse import urlparse
        host = urlparse(app.config.get('RAT_BASE_URL') or '').hostname or ''
        if host in ('127.0.0.1', 'localhost'):
            add('warn', 'recaptcha', 'RECAPTCHA_DISABLED is on: forms are not protected (local tests only)')
        else:
            add('fail', 'recaptcha', 'RECAPTCHA_DISABLED is on: registration and password reset are not protected; '
                'remove it from the environment / .env of this server')

    # mail
    sender = app.config.get('SECURITY_EMAIL_SENDER') or ''
    if not sender or 'yourdomain' in sender:
        add('warn', 'mail', f'SECURITY_EMAIL_SENDER is not set ({sender or "empty"}): registration, password and '
                            'export e-mails are sent from this placeholder; set your sender address')
    if app.config.get('MAIL_SIMULATE'):
        add('warn', 'mail', 'MAIL_SIMULATE is on: e-mails are not sent but written to the log (local tests only)')
        if mail_to:
            from flask_mail import Message
            from . import mail
            mail.send(Message('RAT: test e-mail (check-setup)', recipients=[mail_to], sender=sender or None,
                              body='This e-mail was sent by  flask --app app check-setup.'))
    elif not app.config.get('MAIL_SERVER') or not app.config.get('MAIL_PASSWORD'):
        add('warn', 'mail', 'MAIL_SERVER or MAIL_PASSWORD is not set: no export e-mails')
    elif mail_to:
        try:
            from flask_mail import Message
            from . import mail
            mail.send(Message('RAT: test e-mail (check-setup)', recipients=[mail_to], sender=sender or None,
                              body='This e-mail was sent by  flask --app app check-setup.'))
            add('ok', 'mail', f'test e-mail sent to {mail_to}')
        except Exception as e:  # noqa: BLE001
            add('fail', 'mail', f'sending failed: {e}')
    else:
        add('ok', 'mail', f"{app.config['MAIL_SERVER']} configured (--mail-to sends a test e-mail)")

    # storage service
    storage = (app.config.get('STORAGE_BASE_URL') or '').rstrip('/')
    key = app.config.get('API_UPLOAD_KEY') or ''
    if key in PLACEHOLDER_STORAGE_KEYS:
        add('fail', 'storage', 'API_UPLOAD_KEY is empty or a placeholder: uploads and the archive do not work')
    if not storage:
        add('fail', 'storage', 'STORAGE_BASE_URL is not set')
    else:
        from .utils.net import server_side_url
        reach = server_side_url(storage).rstrip('/')           # the way the server itself goes (Docker: internal)
        probe_url = reach + '/download/rat_check_setup.zip'
        try:
            r = requests.get(reach + '/', timeout=timeout)
            if r.status_code != 200:
                add('fail', 'storage', f'{storage}/ answers {r.status_code}')
            else:
                # the current storage service protects /download with the API key (401 without it);
                # an older version has no such route (404)
                if requests.get(probe_url, timeout=timeout).status_code == 401:
                    add('ok', 'storage', f'{storage} is reachable and up to date')
                else:
                    add('warn', 'storage', f'{storage} is reachable but has no /download endpoint '
                                           '(old version): update rat-storage for the export archive')
                    key = ''   # the key test below needs the new endpoint
                if key and key not in PLACEHOLDER_STORAGE_KEYS:
                    if requests.get(probe_url, headers={'X-API-Key': key}, timeout=timeout).status_code == 401:
                        add('fail', 'storage', 'the storage service rejects API_UPLOAD_KEY: the keys differ')
                    else:
                        add('ok', 'storage', 'API_UPLOAD_KEY is accepted')
        except requests.RequestException as e:
            add('fail', 'storage', f'{storage} is not reachable: {e.__class__.__name__}')
    local = app.config.get('STORAGE_FOLDER') or ''
    if local and os.path.isdir(local):
        add('ok', 'archive', f'reads files directly from {local}')
    else:
        add('ok', 'archive', 'reads files through the storage service (STORAGE_FOLDER is not on this server)')

    # browser extension offered for download
    path = os.path.join(app.root_path, 'static', 'rat-extension.zip')
    try:
        with zipfile.ZipFile(path) as z:
            version = json.loads(z.read('manifest.json'))['version']
        add('ok', 'extension', f'rat-extension.zip offers version {version}')
    except Exception as e:  # noqa: BLE001
        add('warn', 'extension', f'rat-extension.zip is not readable: {e}')
    return out


@app.cli.command("page-retention")
@click.option("--run", "run_now", is_flag=True, help="Run one pass now (notices, reminders, removals), as the export worker does every hour.")
def page_retention(run_now):
    """Show when the saved result pages of each study are removed (STORAGE_RETENTION_MONTHS)."""
    from .utils.page_retention import STRIP_BATCH, due, retention_months, run_retention, strip_days, strippable
    days = strip_days()
    if days is None:
        click.echo("STORAGE_STRIP_SCREENSHOTS_DAYS is empty: screenshots of pages only classifiers use are kept.")
    else:
        n = len(strippable(limit=STRIP_BATCH))
        click.echo(f"Screenshots of pages only classifiers use are removed {days} days after saving: "
                   f"{n}{'+' if n == STRIP_BATCH else ''} page(s) due now ({STRIP_BATCH} per hour).")
    months = retention_months()
    if not months:
        click.echo("STORAGE_RETENTION_MONTHS is 0: saved pages are kept forever.")
        if run_now:
            click.echo(f"\n{run_retention()}")
        return
    click.echo(f"Saved pages are removed {months} months after the last activity of a study.\n")
    click.echo(f"{'study':>6}  {'pages':>7}  {'last activity':<13}  {'removal on':<11}  next step")
    for study, last, pages, when, step in due():
        click.echo(f"{study.id:>6}  {pages:>7}  {last:%Y-%m-%d}     {when:%Y-%m-%d}   {step}")
    if run_now:
        click.echo(f"\n{run_retention()}")


@app.cli.command("check-setup")
@click.option("--mail-to", default=None, help="Also send a test e-mail to this address.")
def check_setup_command(mail_to):
    """Check the installation after an update: database, exports, mail, storage (see UPGRADE.md)."""
    results = _check_results(mail_to=mail_to)
    marks = {'ok': 'OK  ', 'warn': 'WARN', 'fail': 'FAIL'}
    for status, topic, message in results:
        click.echo(f"{marks[status]}  {topic:14} {message}")
    failed = sum(1 for s, _, _ in results if s == 'fail')
    warned = sum(1 for s, _, _ in results if s == 'warn')
    click.echo(f"\n{failed} problem(s), {warned} warning(s).")
    if failed:
        raise SystemExit(1)
