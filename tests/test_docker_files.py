"""
Docker setup (docker/README.md): compose files, settings examples, entrypoints and docker/rat.
Checked without Docker: the files fit together, and no secret can end up in an image or in Git.
"""
import os
import re
import shutil
import subprocess
import unittest

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCKER = os.path.join(ROOT, 'docker')
BASH = shutil.which('bash')


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def env_keys(name):
    return {line.split('=', 1)[0] for line in read('docker', name).splitlines()
            if re.match(r'^[A-Z_][A-Z0-9_]*=', line)}


class ComposeTest(unittest.TestCase):

    def test_every_setting_the_compose_files_need_is_in_the_examples(self):
        for compose, example in (('compose.web.yml', 'web.env.example'), ('compose.backend.yml', 'backend.env.example')):
            text = read('docker', compose)
            needed = set(re.findall(r'\$\{([A-Z_][A-Z0-9_]*)(?::?[-?][^}]*)?\}', text))
            optional = set(re.findall(r'\$\{([A-Z_][A-Z0-9_]*):-', text))
            missing = needed - optional - env_keys(example)
            self.assertFalse(missing, f'{compose} needs {missing}, not in {example}')

    def test_the_database_is_closed_by_default_and_protected_when_open(self):
        web = yaml.safe_load(read('docker', 'compose.web.yml'))
        self.assertEqual(web['services']['db']['ports'], ['${DB_PUBLISH:-127.0.0.1:5432}:5432'])
        start = read('docker', 'postgres', 'db-start.sh')
        self.assertIn('hostssl all  all  $net  scram-sha-256', start)     # backends only encrypted
        self.assertNotIn('0.0.0.0/0', start)
        self.assertNotIn(' trust', start.replace('local   all  all                  trust', ''))
        backend = yaml.safe_load(read('docker', 'compose.backend.yml'))
        self.assertEqual(backend['services']['backend']['environment']['PGSSLMODE'], '${PGSSLMODE:-require}')

    def test_data_lives_in_volumes(self):
        web = yaml.safe_load(read('docker', 'compose.web.yml'))
        self.assertTrue({'db', 'storage', 'exports', 'logs', 'caddy_data'} <= set(web['volumes']))
        self.assertIn('db:/var/lib/postgresql', web['services']['db']['volumes'])
        self.assertIn('storage:/data/storage', web['services']['storage']['volumes'])
        self.assertIn('storage:/data/storage:ro', web['services']['frontend']['volumes'])

    def test_the_same_host_backend_joins_the_web_network(self):
        same = yaml.safe_load(read('docker', 'compose.backend.same-host.yml'))
        self.assertEqual(same['networks']['web'], {'name': 'rat-web_default', 'external': True})
        self.assertEqual(yaml.safe_load(read('docker', 'compose.web.yml'))['name'], 'rat-web')


class SecretsTest(unittest.TestCase):

    def test_secrets_never_go_into_an_image(self):
        ignore = read('.dockerignore').splitlines()
        for pattern in ('**/.env', '**/*.env', 'rat-backend/config/config_db.ini', 'rat-backend/config/config_sources.ini',
                        'rat-backend/query_sampler/google-ads.yaml', '**/google-service-account.json', 'docker/*.env',
                        'rat-update-kit/'):
            self.assertIn(pattern, ignore)

    def test_no_code_folder_is_left_out_of_the_images(self):
        # local test 2026-12-09: "**/exports/" (meant for the folder of finished exports) also dropped
        # app/templates/exports/, and the export page failed with 500 in Docker
        tracked = subprocess.run(['git', 'ls-files', 'rat-frontend', 'rat-backend', 'rat-storage'], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.splitlines()
        for pattern in read('.dockerignore').splitlines():
            m = re.fullmatch(r'\*\*/([\w.-]+)/', pattern.strip())
            if not m:
                continue
            hit = [f for f in tracked if f'/{m.group(1)}/' in f'/{f}' and not f.endswith('.gitignore')]
            self.assertEqual(hit, [], f'{pattern} leaves out code: {hit[:3]}')

    def test_settings_files_are_not_in_git(self):
        ignore = read('docker', '.gitignore').splitlines()
        self.assertIn('*.env', ignore)
        self.assertIn('!*.env.example', ignore)
        self.assertIn('backups/', ignore)

    def test_the_google_key_file_only_on_the_server_never_in_git_or_an_image(self):
        # usage figures in Google Sheets (flask sync-analytics): the key file lives in docker/private/ on the live
        # server; a staging server without it sends nothing
        frontend = yaml.safe_load(read('docker', 'compose.web.yml'))['services']['frontend']
        self.assertIn('./private:/run/rat-private:ro', frontend['volumes'])
        self.assertEqual(frontend['environment']['GOOGLE_SERVICE_ACCOUNT_FILE'],
                         '/run/rat-private/google-service-account.json')
        self.assertIn('private/', read('docker', '.gitignore').splitlines())
        self.assertIn('docker/private/', read('.dockerignore').splitlines())
        self.assertNotIn("'google-service-account.json'", read('rat-frontend', 'app', 'views', 'dashboard.py'))

    def test_the_examples_hold_no_secrets(self):
        for example in ('web.env.example', 'backend.env.example'):
            for line in read('docker', example).splitlines():
                key, _, value = line.partition('=')
                if any(word in key for word in ('KEY', 'SALT', 'PASSWORD', 'SECRET')) and not key.startswith('#'):
                    self.assertEqual(value.strip(), '', f'{example}: {key} must be empty')


class ScriptsTest(unittest.TestCase):

    def test_flask_and_psql_run_from_cron_without_a_terminal(self):
        # "docker compose exec" without -T stops with "the input device is not a TTY" when cron runs it
        rat = read('docker', 'rat')
        self.assertIn('no_tty() { [ -t 0 ] && [ -t 1 ] || echo "-T"; }', rat)
        self.assertIn('flask) shift; web exec $(no_tty) frontend flask', rat)
        self.assertIn('psql) shift; web exec $(no_tty) db psql', rat)

    def test_shell_syntax(self):
        for script in ('rat', 'frontend-entrypoint.sh', 'backend-entrypoint.sh', os.path.join('postgres', 'db-start.sh'),
                       os.path.join('postgres', '10-rat-install.sh')):
            r = subprocess.run([BASH, '-n', os.path.join(DOCKER, script)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f'{script}: {r.stderr}')

    def test_a_new_database_is_installed_completely_or_not_at_all(self):
        # local test 2026-12-09: the dump's "CREATE SCHEMA public" stopped the installation (a new database has the
        # schema; with Windows line endings the line ends in \r); PostgreSQL then started with a half database
        install = read('docker', 'postgres', '10-rat-install.sh')
        self.assertIn(r"sed -E '/^CREATE SCHEMA public;\r?$/d'", install)
        self.assertIn('ON_ERROR_STOP=1', install)
        self.assertLess(install.index('rat-db-install.sql'), install.index("IS 'RAT installed'"))   # the mark last
        r = subprocess.run([BASH, '-c', r"""printf 'SET a;\r\nCREATE SCHEMA public;\r\nCREATE TABLE t ();\nCREATE SCHEMA public;\n'"""
                            r""" | sed -E '/^CREATE SCHEMA public;\r?$/d'"""], capture_output=True)
        self.assertEqual(r.stdout.replace(b'\r', b''), b'SET a;\nCREATE TABLE t ();\n')   # (Git Bash's sed drops \r)
        entry = read('docker', 'frontend-entrypoint.sh')
        self.assertIn("to_regclass('public.alembic_version') IS NOT NULL THEN 'ok'", entry)
        self.assertIn("= 'RAT installed' THEN 'ok'", entry)
        self.assertIn('the database is not installed completely', entry)
        web = yaml.safe_load(read('docker', 'compose.web.yml'))
        self.assertIn('pg_isready -h 127.0.0.1', web['services']['db']['healthcheck']['test'][1])
        self.assertIn('./postgres/10-rat-install.sh:/docker-entrypoint-initdb.d/10-rat-install.sh:ro',
                      web['services']['db']['volumes'])

    def test_the_frontend_migrates_unless_going_back(self):
        entry = read('docker', 'frontend-entrypoint.sh')
        self.assertIn('if [ "${RAT_MIGRATE:-true}" = true ]; then', entry)
        self.assertLess(entry.index('flask --app app db upgrade'), entry.index('exec gunicorn'))
        rat = read('docker', 'rat')
        self.assertIn('RAT_MIGRATE="$migrate" web up -d --no-deps --force-recreate frontend', rat)   # the frontend starts with it
        self.assertIn('[ "${1:-}" = --no-migrate ] && migrate=false', rat)

    def test_an_update_backs_up_first_and_never_overwrites_local_changes(self):
        rat = read('docker', 'rat')
        update = rat[rat.index('cmd_update() {'):]
        update = update[:update.index('\n}\n')]
        self.assertLess(update.index('git status --porcelain'), update.index('cmd_backup_db'))
        self.assertLess(update.index('cmd_backup_db'), update.index('git fetch'))
        self.assertIn('--ff-only', update)

    def test_rebuild_always_runs_the_new_images_of_rat_s_own_services(self):
        # test server 2026-12-10: "up --build" rebuilt the storage image but kept the old container running
        rat = read('docker', 'rat')
        rebuild = rat[rat.index('cmd_rebuild() {'):]
        rebuild = rebuild[:rebuild.index('\n}\n')]
        self.assertIn('web up -d --remove-orphans db caddy', rebuild)            # database and Caddy keep running
        self.assertIn('web up -d --no-deps --force-recreate frontend export-worker storage', rebuild)
        self.assertIn('backend up -d --remove-orphans --force-recreate backend', rebuild)
        self.assertLess(rebuild.index('web build'), rebuild.index('--force-recreate frontend'))

    def test_an_update_rebuilds_with_the_new_script_and_stable_image_ids(self):
        # test server 2026-12-10: update ran the rebuild of the script it had read before git brought the new one,
        # and every build gave the images new IDs (build provenance), shown as "sha256:..." in docker/rat status
        rat = read('docker', 'rat')
        update = rat[rat.index('cmd_update() {'):]
        update = update[:update.index('\n}\n')]
        self.assertIn('exec "$DIR/rat" rebuild', update)
        self.assertNotIn('  cmd_rebuild\n', update)
        self.assertIn('export BUILDX_NO_DEFAULT_ATTESTATIONS=1', rat)

    def test_refresh_builds_fresh_images_with_the_same_code(self):
        # without it, Chrome stays at the version of the first build (the install step comes from Docker's cache)
        rat = read('docker', 'rat')
        refresh = rat[rat.index('cmd_refresh() {'):]
        refresh = refresh[:refresh.index('\n}\n')]
        self.assertLess(refresh.index('cmd_backup_db'), refresh.index('build --pull --no-cache'))
        self.assertEqual(refresh.count('build --pull --no-cache'), 2)          # web and backend
        self.assertIn('web pull db caddy', refresh)
        self.assertNotIn('git ', refresh)                                       # the code stays as it is
        self.assertIn('refresh) cmd_refresh ;;', rat)
        self.assertIn('docker/rat refresh', read('docker', 'README.md'))
        self.assertIn('0 4 1 * * cd ~/rat-software && docker/rat refresh', read('docker', 'README.md'))

    def test_the_help_lists_every_command(self):
        rat = read('docker', 'rat')
        commands = set(re.findall(r'^  ([a-z-]+)\)', rat, re.M))
        helptext = rat[:rat.index('set -euo pipefail')]
        for command in commands - {'rebuild', 'backup-db'}:            # internal: used by deploy/rat-deploy.sh
            self.assertRegex(helptext, rf'docker/rat (\S+ \| )*{command}\b')
        self.assertEqual(rat.count("sed -n '2,18p'"), 1)               # the help shows all of these lines

    def test_the_backend_settings_are_written_from_the_environment(self):
        entry = read('docker', 'backend-entrypoint.sh')
        for key in ('RAT_DB_NAME', 'RAT_DB_USER', 'RAT_DB_PASSWORD', 'RAT_DB_HOST', 'RAT_JOB_SERVER', 'RAT_STORAGE_URL',
                    'RAT_STORAGE_API_KEY'):
            self.assertIn(f'need("{key}")', entry)
            self.assertIn(key, read('docker', 'backend.env.example'))
        self.assertIn('os.umask(0o077)', entry)                         # the password file only for this user


if __name__ == '__main__':
    unittest.main()


class OwnInstallationTest(unittest.TestCase):
    """Another institution runs its own RAT with docker/README.md: every setting it needs is in the examples."""

    @staticmethod
    def keys(text):
        return {line.split('=', 1)[0].lstrip('# ').strip() for line in text.splitlines()
                if '=' in line and not line.lstrip('# ').startswith(('http', 'port'))}

    def test_web_env_example_has_the_operator_settings(self):
        example = self.keys(read('docker', 'web.env.example'))
        for key in ('RAT_PRIVACY_URL', 'RAT_IMPRINT_URL', 'RAT_CONTACT_URL', 'RAT_CONTACT_EMAIL', 'MAIL_USE_TLS',
                    'RAT_ANALYTICS_SHEET'):
            self.assertIn(key, example)

    def test_query_sampler_example_has_every_google_ads_setting(self):
        tpl = {k for k in self.keys(read('rat-backend', 'query_sampler', '.env.tpl')) if k.startswith('GOOGLE_ADS_')}
        example = read('docker', 'query_sampler.env.example')
        self.assertEqual({k for k in self.keys(example) if k.startswith('GOOGLE_ADS_')}, tpl)
        # empty values: an unconfigured query sampler stops with "missing: ..." instead of trying placeholders
        for line in example.splitlines():
            if line.startswith('GOOGLE_ADS_'):
                self.assertTrue(line.endswith('='), line)

    def test_setup_copies_the_query_sampler_example(self):
        script = read('docker', 'rat')
        self.assertIn('cp "$DIR/query_sampler.env.example" "$DIR/query_sampler.env"', script)
        # the example is in Git (docker/.gitignore leaves out *.env, but not *.env.example)
        tracked = subprocess.run(['git', 'check-ignore', '-q', 'docker/query_sampler.env.example'], cwd=ROOT)
        self.assertEqual(tracked.returncode, 1)

    def test_the_guide_covers_an_own_installation(self):
        guide = read('docker', 'README.md')
        for heading in ('## Running RAT for your institution', '## Query sampler (optional)',
                        '## Usage figures in a Google Sheet (optional)'):
            self.assertIn(heading, guide)
        self.assertIn('docker/README.md', read('README.md'))
        self.assertNotIn('Here is the polished', read('README.md'))
