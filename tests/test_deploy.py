"""
Deployment (DEPLOYMENT.md): deploy/rat-deploy.sh on a server and .github/workflows/deploy.yml.

The script is run for real with bash against a small git repository; pip, flask, pg_dump, sudo, systemctl
and flock are stand-ins that write what they were asked to do into a log file.
"""
import os
import shutil
import stat
import shlex
import subprocess
import sys
import textwrap
import unittest

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'deploy', 'rat-deploy.sh')
WORKFLOW = os.path.join(ROOT, '.github', 'workflows', 'deploy.yml')
BASH = shutil.which('bash')          # not the WSL bash.exe Windows itself would find first


def _write(path, text, executable=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def _p(path):
    return path.replace('\\', '/')


class DeployScriptTest(unittest.TestCase):

    def setUp(self):
        import tempfile
        self.tmp = _p(tempfile.mkdtemp(prefix='rat_deploy_'))
        self.log = self.tmp + '/calls.log'
        self.tools = self.tmp + '/tools'
        venv = self.tmp + '/venv/bin'
        tool = lambda name, body: _write(f'{self.tools}/{name}', '#!/usr/bin/env bash\n' + body, True)
        tool('flock', 'exit 0\n')
        tool('sudo', '[ "$1" = -n ] && shift\n"$@"\n')
        tool('systemctl', f'echo "systemctl $*" >> "{self.log}"\n')
        # pg_dump: the arguments and whether the password came in the environment
        tool('pg_dump', f'echo "pg_dump $* user=$PGUSER db=$PGDATABASE host=$PGHOST password_given=${{PGPASSWORD:+yes}}" >> "{self.log}"\n'
                        'for a; do case "$a" in --file=*) echo dump > "${a#--file=}";; esac; done\n')
        python = _p(sys.executable)
        for name, body in {
            'pip': f'echo "pip($(basename $(dirname $(dirname $0)))) $*" >> "{self.log}"\n',
            'python': f'exec "{python}" "$@"\n',
            'flask': f'echo "flask $*" >> "{self.log}"\n'
                     'case "$*" in *schema-check*) echo "${SCHEMA_ANSWER:-The database matches app/models.py.}";; esac\n',
        }.items():
            _write(f'{venv}/{name}', '#!/usr/bin/env bash\n' + body, True)

        # "GitHub": a repository with the three parts and the deploy script, branch staging
        self.origin = self.tmp + '/origin'
        os.makedirs(self.origin)
        self.git(self.origin, 'init', '-q', '-b', 'staging')
        for part in ('rat-frontend/app.py', 'rat-frontend/requirements.txt', 'rat-frontend/migrations/versions/0001.py',
                     'rat-storage/storage_service.py', 'rat-storage/requirements.txt',
                     'rat-backend/backend_controller_start.py', 'rat-backend/requirements.txt'):
            _write(f'{self.origin}/{part}', 'v1\n')
        shutil.copytree(os.path.join(ROOT, 'deploy'), self.origin + '/deploy',
                        ignore=shutil.ignore_patterns('__pycache__'))
        self.commit('initial')

        # the server's checkout
        self.repo = self.tmp + '/server/rat-software'
        self.git(self.tmp, 'clone', '-q', '-b', 'staging', self.origin, self.repo)
        # the server's own settings (not in the repository)
        _write(self.repo + '/rat-frontend/.env', 'SQLALCHEMY_DATABASE_URI=postgresql+psycopg2://rat:secret%21@db.local:5433/rat_live\n')
        self.conf = self.tmp + '/rat-deploy.conf'
        _write(self.conf, textwrap.dedent(f"""\
            ROLE=all
            ALLOWED_BRANCH=staging
            REPO_DIR={self.repo}
            FRONTEND_VENV={self.tmp}/venv
            STORAGE_VENV={self.tmp}/venv
            BACKEND_VENV={self.tmp}/venv
            BACKUP_DIR={self.tmp}/backups
            LOCK_FILE={self.tmp}/deploy.lock
            PG_DUMP="{shlex.quote(_p(BASH))} {self.tools}/pg_dump"
        """))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, cwd, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.org',
                   GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.org')
        return subprocess.run(['git', *args], cwd=cwd, env=env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, message, changes=None):
        for path, text in (changes or {}).items():
            _write(f'{self.origin}/{path}', text)
        self.git(self.origin, 'add', '-A')
        self.git(self.origin, 'commit', '-q', '-m', message)
        return self.git(self.origin, 'rev-parse', 'HEAD')

    def deploy(self, *args, ssh_command=None, schema_answer=None):
        env = dict(os.environ, RAT_DEPLOY_CONF=self.conf, SYSTEMCTL=self.tools + '/systemctl',
                   PATH=self.tools + os.pathsep + os.environ.get('PATH', ''))
        env.pop('SSH_ORIGINAL_COMMAND', None)
        env.pop('SQLALCHEMY_DATABASE_URI', None)      # set by other tests; the server's .env is meant here
        if ssh_command is not None:
            env['SSH_ORIGINAL_COMMAND'] = ssh_command
        if schema_answer is not None:
            env['SCHEMA_ANSWER'] = schema_answer
        if os.path.exists(self.log):
            os.remove(self.log)
        # the server's copy of the script (as /usr/local/bin/rat-deploy links to it)
        r = subprocess.run([BASH, self.repo + '/deploy/rat-deploy.sh', *args], env=env, capture_output=True,
                           text=True, timeout=120)
        calls = open(self.log, encoding='utf-8').read().splitlines() if os.path.exists(self.log) else []
        return r, calls

    def head(self):
        return self.git(self.repo, 'rev-parse', 'HEAD')

    # --------------------------------------------------------------------------------------------------------

    def test_a_backend_change_restarts_only_the_backend(self):
        sha = self.commit('backend fix', {'rat-backend/backend_controller_start.py': 'v2\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.head(), sha)
        self.assertIn('systemctl restart rat-backend', calls)
        self.assertFalse([c for c in calls if 'rat-frontend' in c or 'rat-storage' in c or c.startswith('pip')])
        self.assertIn('flask --app app check-setup', calls)        # staging runs the frontend too
        self.assertNotIn('flask --app app db upgrade', calls)

    def test_a_migration_is_backed_up_first_and_checked(self):
        sha = self.commit('new column', {'rat-frontend/migrations/versions/0002.py': 'v1\n',
                                         'rat-frontend/requirements.txt': 'v2\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pos = lambda prefix: next(i for i, c in enumerate(calls) if c.startswith(prefix))
        self.assertTrue(calls[pos('pip(venv) install')].endswith('rat-frontend/requirements.txt'))
        # backup, then migration, then the check, then the restarts
        self.assertLess(pos('pg_dump'), pos('flask --app app db upgrade'))
        self.assertLess(pos('flask --app app db upgrade'), pos('flask --app app schema-check'))
        self.assertLess(pos('flask --app app schema-check'), pos('systemctl restart rat-frontend'))
        self.assertIn('systemctl restart rat-export-worker', calls)
        self.assertNotIn('systemctl restart rat-backend', calls)
        self.assertEqual(len(os.listdir(self.tmp + '/backups')), 1)
        dump = calls[pos('pg_dump')]
        self.assertIn('user=rat db=rat_live host=db.local password_given=yes', dump)
        # the password is neither printed nor an argument of pg_dump (visible in the process list)
        self.assertNotIn('secret', r.stdout + r.stderr + '\n'.join(calls))
        self.assertNotIn('--dbname', dump)

    def test_a_database_that_does_not_match_stops_before_the_restart(self):
        sha = self.commit('new column', {'rat-frontend/migrations/versions/0002.py': 'v1\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha, schema_answer='missing column: study.x')
        self.assertEqual(r.returncode, 1)
        self.assertIn('database does not match', r.stderr)
        self.assertNotIn('systemctl restart rat-frontend', calls)
        self.assertIn('Back to the old version', r.stdout + r.stderr)

    def test_going_back_skips_the_migration_the_old_code_does_not_know(self):
        first = self.head()
        sha = self.commit('new column', {'rat-frontend/migrations/versions/0002.py': 'v1\n'})
        self.assertEqual(self.deploy('--branch', 'staging', '--ref', sha)[0].returncode, 0)
        r, calls = self.deploy('--branch', 'staging', '--ref', first, '--force')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.head(), first)
        self.assertIn('going back to an older version: no database migration', r.stdout)
        self.assertNotIn('flask --app app db upgrade', calls)
        self.assertFalse([c for c in calls if c.startswith('pg_dump')])
        for service in ('rat-frontend', 'rat-export-worker', 'rat-storage', 'rat-backend'):
            self.assertIn(f'systemctl restart {service}', calls)     # --force: everything is restarted

    def _docker_mode(self):
        """The server runs RAT with Docker: docker/rat is a stand-in that logs its commands."""
        _write(self.origin + '/docker/rat', f'#!/usr/bin/env bash\necho "docker/rat $*" >> "{self.log}"\n', True)
        self.git(self.origin, 'add', 'docker/rat')
        self.git(self.origin, 'update-index', '--chmod=+x', 'docker/rat')
        with open(self.conf, 'a', encoding='utf-8', newline='\n') as f:
            f.write('MODE=docker\n')

    def test_docker_backs_up_before_a_migration_then_rebuilds_and_checks(self):
        self._docker_mode()
        sha = self.commit('new column', {'rat-frontend/migrations/versions/0002.py': 'v1\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, ['docker/rat backup-db', 'docker/rat rebuild', 'docker/rat check'])

    def test_docker_without_migration_and_going_back(self):
        self._docker_mode()
        first = self.commit('docker mode')
        self.assertEqual(self.deploy('--branch', 'staging', '--ref', first)[0].returncode, 0)
        sha = self.commit('backend fix', {'rat-backend/backend_controller_start.py': 'v2\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha)
        self.assertEqual(calls, ['docker/rat rebuild', 'docker/rat check'], r.stdout + r.stderr)
        r, calls = self.deploy('--branch', 'staging', '--ref', first, '--force')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, ['docker/rat rebuild --no-migrate', 'docker/rat check'])

    def test_changes_on_the_server_are_never_overwritten(self):
        before = self.head()
        _write(self.repo + '/rat-frontend/app.py', 'edited on the server\n')
        sha = self.commit('update', {'rat-backend/backend_controller_start.py': 'v2\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha)
        self.assertEqual(r.returncode, 1)
        self.assertIn('rat-frontend/app.py', r.stderr)
        self.assertEqual(self.head(), before)
        self.assertEqual(open(self.repo + '/rat-frontend/app.py', encoding='utf-8').read(), 'edited on the server\n')
        self.assertEqual(calls, [])

    def test_a_server_only_takes_its_own_branch_and_commits_on_it(self):
        sha = self.commit('update', {'rat-backend/backend_controller_start.py': 'v2\n'})
        r, _ = self.deploy('--branch', 'main', '--ref', sha)
        self.assertEqual(r.returncode, 1)
        self.assertIn("deploys only 'staging'", r.stderr)
        self.git(self.origin, 'checkout', '-q', '-b', 'other')
        other = self.commit('elsewhere', {'rat-backend/x.py': 'v1\n'})
        self.git(self.origin, 'checkout', '-q', 'staging')
        self.git(self.repo, 'fetch', '-q', 'origin', 'other')
        r, calls = self.deploy('--branch', 'staging', '--ref', other)
        self.assertEqual(r.returncode, 1)
        self.assertIn('is not on staging', r.stderr)
        self.assertEqual(calls, [])

    def test_the_deploy_key_can_run_nothing_else(self):
        sha = self.commit('update', {'rat-backend/backend_controller_start.py': 'v2\n'})
        r, calls = self.deploy(ssh_command=f'rat-deploy --branch staging --ref {sha}; rm -rf /')
        self.assertEqual(r.returncode, 1)
        self.assertIn('refused', r.stderr)
        self.assertEqual(calls, [])
        r, calls = self.deploy(ssh_command=f'rat-deploy --branch staging --ref {sha}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('systemctl restart rat-backend', calls)

    def test_dry_run_changes_nothing(self):
        before = self.head()
        sha = self.commit('new column', {'rat-frontend/migrations/versions/0002.py': 'v1\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha, '--dry-run')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.head(), before)
        self.assertEqual(calls, [])
        self.assertIn('would run: pg_dump into', r.stdout)
        self.assertIn('would run: sudo -n', r.stdout)
        self.assertNotIn('secret', r.stdout + r.stderr)
        self.assertNotIn('FAILED', r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.tmp + '/backups'))

    def test_a_failed_backup_stops_before_the_migration(self):
        _write(self.tools + '/pg_dump', '#!/usr/bin/env bash\necho "connection refused" >&2; exit 1\n', True)
        sha = self.commit('new column', {'rat-frontend/migrations/versions/0002.py': 'v1\n'})
        r, calls = self.deploy('--branch', 'staging', '--ref', sha)
        self.assertEqual(r.returncode, 1)
        self.assertIn('database backup failed: no migration was run', r.stderr)
        self.assertNotIn('flask --app app db upgrade', calls)
        self.assertIn('Back to the old version', r.stderr)

    def test_the_same_commit_again_does_nothing(self):
        r, calls = self.deploy('--branch', 'staging', '--ref', self.head())
        self.assertEqual(r.returncode, 0)
        self.assertIn('nothing to do', r.stdout)
        self.assertEqual(calls, [])


class DbBackupTest(unittest.TestCase):
    """deploy/db_backup.py: the connection string becomes libpq environment variables."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('db_backup', os.path.join(ROOT, 'deploy', 'db_backup.py'))
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_sqlalchemy_uri(self):
        env = self.mod.pg_env('postgresql+psycopg2://rat:p%40ss%21@10.0.0.5:5433/rat_db?sslmode=require', base={})
        self.assertEqual(env, {'PGHOST': '10.0.0.5', 'PGPORT': '5433', 'PGUSER': 'rat', 'PGPASSWORD': 'p@ss!',
                               'PGDATABASE': 'rat_db', 'PGSSLMODE': 'require'})

    def test_defaults_and_other_databases(self):
        env = self.mod.pg_env('postgresql://rat@/rat_db', base={})
        self.assertEqual((env['PGHOST'], env['PGPORT'], env['PGPASSWORD']), ('localhost', '5432', ''))
        with self.assertRaises(ValueError):
            self.mod.pg_env('sqlite:///rat.db', base={})


class DeployWorkflowTest(unittest.TestCase):

    def setUp(self):
        with open(WORKFLOW, encoding='utf-8') as f:
            self.text = f.read()
        self.wf = yaml.safe_load(self.text)
        self.on = self.wf.get('on', self.wf.get(True))       # YAML 1.1 reads "on" as True

    def test_only_tested_pushes_of_the_rat_repository_are_deployed(self):
        run = self.on['workflow_run']
        self.assertEqual(run['workflows'], ['Unit Tests'])
        self.assertEqual(sorted(run['branches']), ['main', 'staging'])
        cond = self.wf['jobs']['target']['if']
        for part in ("github.repository == 'rat-software/rat-software'", "conclusion == 'success'",
                     "workflow_run.event == 'push'", 'head_repository.full_name == github.repository'):
            self.assertIn(part, cond)

    def test_live_waits_for_approval_and_updates_the_frontend_first(self):
        prod = self.wf['jobs']['production']
        self.assertEqual(prod['environment'], 'production')
        self.assertEqual(self.wf['jobs']['staging']['environment'], 'staging')
        names = [s['name'] for s in prod['steps']]
        self.assertLess(names.index('Live frontend and storage'), names.index('Live backend servers'))

    def test_no_server_details_and_no_unchecked_host_keys(self):
        self.assertNotIn('StrictHostKeyChecking=no', self.text)
        self.assertEqual(self.text.count('StrictHostKeyChecking=yes'), 3)
        self.assertNotIn('uses: appleboy', self.text)                  # plain ssh, no third-party action
        for word in ('haw-hamburg', '141.22.', '.de'):
            self.assertNotIn(word, self.text)
        self.assertEqual(self.wf['permissions'], {'contents': 'read'})


if __name__ == '__main__':
    unittest.main()
