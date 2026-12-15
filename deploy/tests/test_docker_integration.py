"""Docker-backed checks of the database bootstrap and the backup round trip.

Skipped unless REWI_DOCKER_TESTS=1 (they pull/build images and take about a
minute). They exercise the real artefacts, not copies:

* deploy/postgres/initdb/ in postgis/postgis:17-3.5, exactly as compose mounts
  it: the three databases, every role, ownership, extensions and the
  password guard (R3);
* deploy/backup/ (the rewi/backup image): init a local restic repository,
  back up all three databases plus a file volume, damage both, restore, and
  check that the data and files came back (architecture.md 12.2).

Run: REWI_DOCKER_TESTS=1 python3 -m pytest deploy/tests/test_docker_integration.py
"""
import os
import re
import secrets
import shutil
import subprocess
import time
import uuid

import pytest
from conftest import DEPLOY, load_yaml

pytestmark = pytest.mark.skipif(
    os.environ.get('REWI_DOCKER_TESTS') != '1' or not shutil.which('docker'),
    reason='set REWI_DOCKER_TESTS=1 (needs Docker)')

PASSWORD_VARS = ['POSTGRES_PASSWORD', 'CKAN_DB_PASSWORD', 'DATASTORE_RW_PASSWORD',
                 'DATASTORE_RO_PASSWORD', 'WH_OWNER_PASSWORD', 'WH_LOADER_PASSWORD',
                 'WH_MART_PASSWORD', 'WH_DOSSIER_PASSWORD', 'WH_APP_PASSWORD',
                 'WH_TRAINER_PASSWORD', 'WH_PROVISIONER_PASSWORD']


def _docker(*args, check=True, timeout=600):
    return subprocess.run(['docker', *args], check=check, capture_output=True, text=True,
                          timeout=timeout)


def _db_image():
    return load_yaml(DEPLOY / 'compose.yaml')['services']['db']['image']


def _wait_ready(container, timeout=180):
    """pg_isready over TCP: only true once initdb finished (see compose)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _docker('exec', container, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres',
                   check=False).returncode == 0:
            return
        state = _docker('inspect', '-f', '{{.State.Running}}', container, check=False).stdout
        if state.strip() != 'true':
            pytest.fail('db container exited:\n' + _docker('logs', container, check=False).stderr)
        time.sleep(2)
    pytest.fail('db not ready in time:\n' + _docker('logs', container, check=False).stderr)


def _start_db(name, network, env, extra_env=None):
    args = ['run', '-d', '--name', name, '--network', network, '--network-alias', 'db',
            '-v', f'{DEPLOY}/postgres/initdb:/docker-entrypoint-initdb.d:ro']
    for key, value in {**env, **(extra_env or {})}.items():
        args += ['-e', f'{key}={value}']
    _docker(*args, _db_image())
    return name


def _psql(container, sql, db='postgres', user='postgres'):
    return _docker('exec', container, 'psql', '-X', '-U', user, '-d', db, '-tAc', sql).stdout.strip()


@pytest.fixture(scope='module')
def stack():
    tag = uuid.uuid4().hex[:8]
    network = f'rewi-it-{tag}'
    env = {name: secrets.token_hex(24) for name in PASSWORD_VARS}
    env['POSTGRES_USER'] = 'postgres'
    _docker('network', 'create', network)
    created = []
    try:
        db = _start_db(f'rewi-it-db-{tag}', network, env, {'REWI_CREATE_TEST_DBS': 'true'})
        created.append(db)
        _wait_ready(db)
        yield {'tag': tag, 'network': network, 'env': env, 'db': db, 'created': created}
    finally:
        for name in created:
            _docker('rm', '-f', '-v', name, check=False)
        _docker('network', 'rm', network, check=False)


class TestInitdb:
    def test_databases_and_owners(self, stack):
        rows = _psql(stack['db'], "SELECT datname || ':' || pg_get_userbyid(datdba) FROM pg_database "
                                  "WHERE datname NOT IN ('postgres','template0','template1') ORDER BY 1")
        assert rows.split() == [
            'ckan:ckan', 'ckan_test:ckan', 'datastore:datastore_rw', 'datastore_test:datastore_rw',
            'rewi_evidence:wh_owner', 'rewi_evidence_test:wh_owner']

    def test_roles(self, stack):
        rows = dict(line.split('|') for line in _psql(
            stack['db'], "SELECT rolname, rolcanlogin FROM pg_roles WHERE rolname ~ '^(wh_|ckan$|datastore_)'"
        ).splitlines())
        for role in ('ckan', 'datastore_rw', 'datastore_ro', 'wh_owner', 'wh_loader', 'wh_mart',
                     'wh_dossier', 'wh_app', 'wh_trainer', 'wh_provisioner'):
            assert rows[role] == 't', role
        for role in ('wh_analyst', 'wh_analyst_ext', 'wh_gatekeeper'):
            assert rows[role] == 'f', role

    def test_postgis_as_wh_owner(self, stack):
        version = _psql(stack['db'], 'select postgis_version()', db='rewi_evidence', user='wh_owner')
        assert version.startswith('3.5')
        exts = _psql(stack['db'], 'select extname from pg_extension order by 1', db='rewi_evidence')
        assert {'postgis', 'pg_trgm'} <= set(exts.split())

    @staticmethod
    def _remote_psql(stack, user, password, db):
        """psql from another container on the network, as the services connect
        (inside the db container loopback connections are trusted)."""
        return _docker('run', '--rm', '--network', stack['network'], '-e', f'PGPASSWORD={password}',
                       '--entrypoint', 'psql', _db_image(), '-h', 'db', '-U', user, '-d', db,
                       '-tAc', 'select 1', check=False)

    def test_password_auth_over_the_network(self, stack):
        ok = self._remote_psql(stack, 'wh_mart', stack['env']['WH_MART_PASSWORD'], 'rewi_evidence')
        assert ok.returncode == 0, ok.stderr
        bad = self._remote_psql(stack, 'wh_mart', 'wrong-password', 'rewi_evidence')
        assert bad.returncode != 0
        assert 'password authentication failed' in bad.stderr

    def test_cross_database_isolation(self, stack):
        result = self._remote_psql(stack, 'wh_app', stack['env']['WH_APP_PASSWORD'], 'ckan')
        assert result.returncode != 0
        assert 'permission denied' in result.stderr
        result = self._remote_psql(stack, 'ckan', stack['env']['CKAN_DB_PASSWORD'], 'rewi_evidence')
        assert result.returncode != 0

    def test_web_roles_are_read_only(self, stack):
        for role in ('wh_mart', 'wh_dossier', 'wh_app'):
            setting = _psql(stack['db'], f"SELECT array_to_string(setconfig, ',') FROM pg_db_role_setting "
                                         f"WHERE setrole = '{role}'::regrole")
            assert 'default_transaction_read_only=on' in setting, role

    def test_idempotent_rerun(self, stack):
        """db-bootstrap.sh re-applies the scripts to a live cluster."""
        for script in sorted((DEPLOY / 'postgres' / 'initdb').glob('*.sql')):
            result = _docker('exec', stack['db'], 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1',
                             '-U', 'postgres', '-d', 'postgres', '-f',
                             f'/docker-entrypoint-initdb.d/{script.name}', check=False)
            assert result.returncode == 0, f'{script.name}: {result.stderr}'

    def test_short_password_aborts_bootstrap(self, stack):
        name = f'rewi-it-badpw-{stack["tag"]}'
        stack['created'].append(name)
        _start_db(name, stack['network'], stack['env'], {'WH_APP_PASSWORD': 'short'})
        deadline = time.time() + 120
        while time.time() < deadline:
            state = _docker('inspect', '-f', '{{.State.Running}}', name).stdout.strip()
            if state != 'true':
                break
            time.sleep(2)
        logs = _docker('logs', name, check=False)
        assert state != 'true', 'bootstrap with a short password must stop the container'
        assert 'WH_APP_PASSWORD' in logs.stdout + logs.stderr


@pytest.fixture(scope='module')
def backup_image():
    image = f'rewi/backup:it-{uuid.uuid4().hex[:8]}'
    _docker('build', '-q', '-t', image, '-f', str(DEPLOY / 'backup' / 'Dockerfile'), str(DEPLOY),
            timeout=900)
    yield image
    _docker('rmi', '-f', image, check=False)


class TestBackupRoundTrip:
    def _run(self, stack, image, files_dir, repo_dir, *cmd, extra_env=None):
        env = {'PGHOST': 'db', 'PGUSER': 'postgres', 'PGPASSWORD': stack['env']['POSTGRES_PASSWORD'],
               'RESTIC_REPOSITORY': '/repo', 'RESTIC_PASSWORD': 'it-' + stack['tag'] * 3,
               'RESTIC_HOST': 'rewi-it', 'TZ': 'UTC', **(extra_env or {})}
        args = ['run', '--rm', '--network', stack['network'],
                '-v', f'{repo_dir}:/repo', '-v', f'{files_dir}:/data/ckan_storage',
                '-v', f'{files_dir.parent / "models"}:/data/models']
        for key, value in env.items():
            args += ['-e', f'{key}={value}']
        return _docker(*args, image, *cmd, check=False, timeout=900)

    @pytest.fixture
    def workdir(self, backup_image, tmp_path):
        """tmp_path, handed back to the test user afterwards: the backup image
        runs as root, so the repository and restored files are root-owned."""
        yield tmp_path
        _docker('run', '--rm', '-v', f'{tmp_path}:/w', backup_image,
                'chown', '-R', f'{os.getuid()}:{os.getgid()}', '/w', check=False)

    def test_backup_then_restore(self, stack, backup_image, workdir):
        tmp_path = workdir
        repo_dir = tmp_path / 'repo'
        files_dir = tmp_path / 'ckan_storage'
        repo_dir.mkdir()
        (tmp_path / 'models').mkdir()
        (tmp_path / 'models' / 'run-1.rds').write_bytes(b'model')
        (files_dir / 'resources' / 'abc').mkdir(parents=True)
        (files_dir / 'resources' / 'abc' / 'data.csv').write_text('a,b\n1,2\n')
        for path in (repo_dir, files_dir, tmp_path / 'models'):
            os.chmod(path, 0o777)
        db = stack['db']
        _psql(db, 'CREATE TABLE public.rewi_it_marker (v text); '
                  "INSERT INTO public.rewi_it_marker VALUES ('before-backup')", db='rewi_evidence')

        init = self._run(stack, backup_image, files_dir, repo_dir, '/usr/local/bin/backup.sh', 'init')
        assert init.returncode == 0, init.stderr
        backup = self._run(stack, backup_image, files_dir, repo_dir, '/usr/local/bin/backup.sh')
        assert backup.returncode == 0, backup.stdout + backup.stderr
        assert 'retention: keep 30 daily, 12 weekly, 12 monthly' in backup.stdout

        runs = self._run(stack, backup_image, files_dir, repo_dir, '/usr/local/bin/restore.sh', 'runs')
        assert re.search(r'run-\d{8}T\d{6}Z', runs.stdout), runs.stderr

        # Damage the data, then restore.
        _psql(db, 'DROP TABLE public.rewi_it_marker', db='rewi_evidence')
        shutil.rmtree(files_dir / 'resources')
        (tmp_path / 'models' / 'run-1.rds').unlink()
        refused = self._run(stack, backup_image, files_dir, repo_dir, '/usr/local/bin/restore.sh', 'all')
        assert refused.returncode != 0 and 'REWI_RESTORE_CONFIRM' in refused.stderr
        restore = self._run(stack, backup_image, files_dir, repo_dir, '/usr/local/bin/restore.sh', 'all',
                            extra_env={'REWI_RESTORE_CONFIRM': 'yes'})
        assert restore.returncode == 0, restore.stdout + restore.stderr

        assert _psql(db, 'SELECT v FROM public.rewi_it_marker', db='rewi_evidence') == 'before-backup'
        assert _psql(db, "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='rewi_evidence'") \
            == 'wh_owner'
        assert _psql(db, 'select postgis_version()', db='rewi_evidence', user='wh_owner').startswith('3.5')
        assert (files_dir / 'resources' / 'abc' / 'data.csv').read_text() == 'a,b\n1,2\n'
        assert (tmp_path / 'models' / 'run-1.rds').read_bytes() == b'model'
