"""Host scripts (deploy/bin), systemd units, initdb SQL and dependency pins.

The bash scripts locate deploy/ from their own path, so each test copies
deploy/bin and .env.example into a temporary tree and runs them there: no test
ever touches the real deploy/.env.
"""
import json
import os
import re
import shutil
import stat
import subprocess

import pytest
from conftest import DEPLOY, REPO

GIT_SHA = re.compile(r'^[0-9a-f]{40}$')


@pytest.fixture
def deploy_copy(tmp_path):
    target = tmp_path / 'deploy'
    shutil.copytree(DEPLOY / 'bin', target / 'bin')
    shutil.copy(DEPLOY / '.env.example', target / '.env.example')
    return target


def _bash(script, *args, cwd=None, env_extra=None):
    env = {'PATH': os.environ['PATH'], 'HOME': os.environ.get('HOME', '/tmp')}
    env.update(env_extra or {})
    return subprocess.run(['bash', str(script), *args], check=False, cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)


def _env_values(path):
    values = {}
    for line in path.read_text().splitlines():
        match = re.match(r'^([A-Z][A-Z0-9_]*)=(.*)$', line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


class TestSecrets:
    def test_replaces_every_placeholder_with_hex(self, deploy_copy):
        env_file = deploy_copy / '.env'
        shutil.copy(deploy_copy / '.env.example', env_file)
        result = _bash(deploy_copy / 'bin' / 'secrets.sh', str(env_file))
        assert result.returncode == 0, result.stderr
        values = _env_values(env_file)
        assert 'CHANGE_ME' not in env_file.read_text().split('# ---', 1)[1].replace(
            'CHANGE_ME_*', '')
        for key in ('CKAN_SECRET_KEY', 'POSTGRES_PASSWORD', 'WH_OWNER_PASSWORD', 'RESTIC_PASSWORD'):
            assert re.fullmatch(r'[0-9a-f]{48}', values[key]), key
        assert len({values['WH_OWNER_PASSWORD'], values['WH_LOADER_PASSWORD']}) == 2
        assert stat.S_IMODE(env_file.stat().st_mode) == 0o600

    def test_idempotent_and_keeps_edited_values(self, deploy_copy):
        env_file = deploy_copy / '.env'
        text = (deploy_copy / '.env.example').read_text().replace(
            'PORTAL_DOMAIN=data.example.org', 'PORTAL_DOMAIN=portal.test')
        env_file.write_text(text)
        _bash(deploy_copy / 'bin' / 'secrets.sh', str(env_file))
        first = _env_values(env_file)
        _bash(deploy_copy / 'bin' / 'secrets.sh', str(env_file))
        assert _env_values(env_file) == first
        assert first['PORTAL_DOMAIN'] == 'portal.test'

    def test_missing_file(self, deploy_copy):
        result = _bash(deploy_copy / 'bin' / 'secrets.sh', str(deploy_copy / 'nope'))
        assert result.returncode == 1


class TestInitEnv:
    def test_creates_env_once(self, deploy_copy):
        script = deploy_copy / 'bin' / 'init-env.sh'
        result = _bash(script, 'data.rewi.test', 'ops@rewi.test')
        assert result.returncode == 0, result.stderr
        values = _env_values(deploy_copy / '.env')
        assert values['PORTAL_DOMAIN'] == 'data.rewi.test'
        assert values['ACME_EMAIL'] == 'ops@rewi.test'
        assert re.fullmatch(r'[0-9a-f]{48}', values['CKAN_DB_PASSWORD'])
        # Never overwrites an existing deployment's secrets.
        assert _bash(script, 'other.test').returncode == 1
        assert _env_values(deploy_copy / '.env')['PORTAL_DOMAIN'] == 'data.rewi.test'

    @pytest.mark.parametrize('domain', ['https://x.org', 'a b', 'x.org/path'])
    def test_rejects_non_host_names(self, deploy_copy, domain):
        assert _bash(deploy_copy / 'bin' / 'init-env.sh', domain).returncode == 1
        assert not (deploy_copy / '.env').exists()


class TestLib:
    def _source(self, deploy_copy, snippet, env_extra=None):
        script = f'set -euo pipefail; . "{deploy_copy}/bin/lib.sh"; {snippet}'
        env = {'PATH': os.environ['PATH']}
        env.update(env_extra or {})
        return subprocess.run(['bash', '-c', script], check=False, env=env, capture_output=True, text=True)

    @pytest.mark.parametrize('rewi_env,extra', [
        ('prod', []), ('staging', ['compose.staging.yaml']), ('dev', ['compose.dev.yaml'])])
    def test_compose_files(self, deploy_copy, rewi_env, extra):
        out = self._source(deploy_copy, 'rewi_compose_files', {'REWI_ENV': rewi_env}).stdout.split()
        files = [os.path.basename(f) for f in out if f != '-f']
        assert files == ['compose.yaml', *extra]

    def test_unknown_env_is_fatal(self, deploy_copy):
        assert self._source(deploy_copy, 'rewi_compose_files', {'REWI_ENV': 'qa'}).returncode == 1

    def test_env_value(self, deploy_copy):
        (deploy_copy / '.env').write_text(
            'A=1\n# B=commented\nB="quoted value"\nC=\'single\'\nA=2\nURL=https://x/y?a=b\n')
        for key, expected in [('A', '2'), ('B', 'quoted value'), ('C', 'single'),
                              ('URL', 'https://x/y?a=b'), ('MISSING', '')]:
            out = self._source(deploy_copy, f'rewi_env_value {key}').stdout
            assert out == expected, key


class TestSystemd:
    UNITS = DEPLOY / 'systemd'

    def _units(self, suffix):
        return sorted(self.UNITS.glob(f'*.{suffix}'))

    def test_every_timer_has_a_service(self):
        timers = {p.stem for p in self._units('timer')}
        services = {p.stem for p in self._units('service')}
        assert timers == services
        assert timers == {'rewi-backup', 'rewi-covariates-refresh', 'rewi-fit-sim-model',
                          'rewi-restore-test'}

    @pytest.mark.parametrize('unit', sorted((DEPLOY / 'systemd').glob('*.service')),
                             ids=lambda p: p.name)
    def test_service_runs_through_hc_run_with_documented_url(self, unit):
        exec_start = re.search(r'^ExecStart=(.*)$', unit.read_text(), re.MULTILINE).group(1).split()
        assert exec_start[0] == '/opt/rewi-data-portal/deploy/bin/hc-run.sh'
        job = exec_start[1]
        var = 'HC_URL_' + job.upper().replace('-', '_')
        assert re.search(rf'^{var}=', (DEPLOY / '.env.example').read_text(), re.MULTILINE), var
        for arg in exec_start[2:]:
            if arg.startswith('/opt/rewi-data-portal/'):
                path = REPO / arg.removeprefix('/opt/rewi-data-portal/')
                assert path.exists() and os.access(path, os.X_OK), arg

    @pytest.mark.parametrize('stem,needle', [
        ('rewi-backup', 'run --rm backup'),
        ('rewi-covariates-refresh', 'run --rm r-batch jobs/covariates_refresh.R'),
        ('rewi-fit-sim-model', 'run --rm r-batch jobs/fit_sim_model.R'),
    ])
    def test_transient_jobs(self, stem, needle):
        assert needle in (self.UNITS / f'{stem}.service').read_text()

    @pytest.mark.parametrize('stem,calendar', [
        ('rewi-backup', '*-*-* 02:00:00 UTC'),            # architecture.md 12.2
        ('rewi-fit-sim-model', 'Sun *-*-* 05:00:00 UTC'),  # weekly
    ])
    def test_schedules(self, stem, calendar):
        text = (self.UNITS / f'{stem}.timer').read_text()
        assert f'OnCalendar={calendar}' in text
        assert 'Persistent=true' in text


class TestBackupScripts:
    def test_retention(self):
        text = (DEPLOY / 'backup' / 'backup.sh').read_text()
        assert '--keep-daily 30 --keep-weekly 12 --keep-monthly 12' in text
        assert 'pg_dump -Fc' in text
        assert 'pg_dumpall --globals-only' in text

    def test_every_database_backed_up(self):
        lib = (DEPLOY / 'backup' / 'lib.sh').read_text()
        assert 'ckan datastore rewi_evidence' in lib

    def test_scripts_are_executable(self):
        for path in [*(DEPLOY / 'bin').glob('*.sh'), *(DEPLOY / 'backup').glob('*.sh'),
                     DEPLOY / 'cron' / 'run-job.sh',
                     REPO / 'ckan' / 'docker-entrypoint.d' / '10-rewi-config.sh']:
            assert os.access(path, os.X_OK), path


class TestInitdb:
    INITDB = DEPLOY / 'postgres' / 'initdb'

    def test_evidence_roles(self):
        sql = (self.INITDB / '30_evidence.sql').read_text()
        for role in ('wh_owner', 'wh_loader', 'wh_mart', 'wh_dossier', 'wh_app', 'wh_trainer'):
            assert f'CREATE ROLE {role} LOGIN' in sql, role
        assert 'CREATE ROLE wh_analyst NOLOGIN' in sql
        # Outside analysts (architecture.md 1.4, 6.7).
        assert 'CREATE ROLE wh_provisioner LOGIN' in sql
        assert 'CREATE ROLE wh_analyst_ext NOLOGIN' in sql
        assert 'CREATE ROLE wh_gatekeeper NOLOGIN CREATEROLE' in sql
        assert 'GRANT wh_analyst_ext TO wh_analyst;' in sql
        assert ('GRANT wh_analyst_ext TO wh_gatekeeper WITH ADMIN OPTION, '
                'INHERIT FALSE, SET FALSE') in sql
        assert 'ALTER ROLE wh_provisioner SET search_path = pg_catalog' in sql
        assert '\\ir lib/gatekeeper.psql' in sql
        assert 'CREATE DATABASE rewi_evidence OWNER wh_owner' in sql
        assert 'CREATE EXTENSION IF NOT EXISTS postgis' in sql
        assert 'CREATE EXTENSION IF NOT EXISTS pg_trgm' in sql
        # Schema DDL and grants belong to the warehouse migrations.
        assert 'CREATE SCHEMA' not in sql.upper().replace('-- ', '')

    def test_gatekeeper_functions(self):
        sql = (self.INITDB / 'lib' / 'gatekeeper.psql').read_text()
        functions = re.findall(r'CREATE OR REPLACE FUNCTION gatekeeper\.(\w+)', sql)
        definers = {'wha_create', 'wha_set_password', 'wha_drop', 'wha_list'}
        assert definers <= set(functions)
        for block in sql.split('CREATE OR REPLACE FUNCTION ')[1:]:
            head = block.split('$fn$', 1)[0]
            # Every function pins its search_path.
            assert 'SET search_path = pg_catalog, pg_temp' in head, head
        assert sql.count('LANGUAGE plpgsql SECURITY DEFINER') + sql.count(
            'LANGUAGE sql STABLE SECURITY DEFINER') == len(definers)
        # Names are only ever interpolated as identifiers, verifiers as
        # literals, after the checks.
        assert "'^wha_[a-z][a-z0-9_]{0,39}$'" in sql
        assert 'CONNECTION LIMIT 2' in sql
        assert 'default_transaction_read_only = on' in sql
        assert 'REVOKE ALL ON ALL FUNCTIONS IN SCHEMA gatekeeper FROM PUBLIC' in sql
        grant = sql.split('GRANT EXECUTE ON FUNCTION', 1)[1]
        assert grant.strip().endswith('TO wh_provisioner;')
        assert 'check_name' not in grant and 'is_ext_login' not in grant
        # Both the dev/prod and the test database get the functions.
        assert '\\ir lib/gatekeeper.psql' in (self.INITDB / '40_test_databases.sql').read_text()

    def test_ckan_and_datastore(self):
        ckan = (self.INITDB / '10_ckan.sql').read_text()
        assert 'CREATE ROLE ckan LOGIN' in ckan and 'CREATE DATABASE ckan OWNER ckan' in ckan
        ds = (self.INITDB / '20_datastore.sql').read_text()
        assert 'CREATE ROLE datastore_rw LOGIN' in ds and 'CREATE ROLE datastore_ro LOGIN' in ds
        assert 'CREATE DATABASE datastore OWNER datastore_rw' in ds

    def test_scripts_run_in_order(self):
        names = sorted(p.name for p in self.INITDB.glob('*.sql'))
        assert names[:3] == ['10_ckan.sql', '20_datastore.sql', '30_evidence.sql']


class TestPins:
    REQS = (REPO / 'ckan' / 'requirements-ext.txt').read_text()

    @pytest.mark.parametrize('name,repo,sha_prefix', [
        ('ckanext-scheming', 'ckan/ckanext-scheming', '8d303d5040d4'),
        ('ckanext-validation', 'qld-gov-au/ckanext-validation', 'ea14c1cbab50'),
    ])
    def test_git_pins(self, name, repo, sha_prefix):
        match = re.search(rf'git\+https://github\.com/{re.escape(repo)}@([0-9a-f]+)', self.REQS)
        assert match, name
        assert GIT_SHA.match(match.group(1)) and match.group(1).startswith(sha_prefix)

    @pytest.mark.parametrize('pin', ['ckanext-dcat==2.4.4', 'ckanext-harvest==1.6.3',
                                     'ckanext-xloader==2.6.0', 'ckanext-spatial==2.3.2',
                                     'frictionless==5.18.0'])
    def test_pypi_pins(self, pin):
        assert re.search(rf'^{re.escape(pin)}$', self.REQS, re.MULTILINE)

    def test_every_requirement_is_pinned(self):
        for line in self.REQS.splitlines():
            line = line.split('#', 1)[0].strip() if not line.startswith('-e git+') else line
            if not line or line == '-e /srv/app/src_extensions/ckanext-rewi_schemas':
                continue
            assert '==' in line or re.search(r'@[0-9a-f]{40}', line), f'unpinned: {line}'

    def test_libraries_used_by_the_extension(self):
        for name in ('GeoAlchemy2', 'shapely', 'PyYAML', 'jsonschema'):
            assert re.search(rf'^{name}==', self.REQS, re.MULTILINE), name

    def test_dockerfile_base_and_supercronic(self):
        dockerfile = (REPO / 'ckan' / 'Dockerfile').read_text()
        assert re.search(r'CKAN_BASE_IMAGE=ckan/ckan-base:2\.11\.6-py3\.10@sha256:[0-9a-f]{64}', dockerfile)
        for arch in ('AMD64', 'ARM64'):
            assert re.search(rf'SUPERCRONIC_SHA256_{arch}=[0-9a-f]{{64}}', dockerfile)
        assert 'sha256sum -c' in dockerfile
        assert 'COPY config/ /srv/app/config/' in dockerfile


class TestRenovate:
    CONFIG = json.loads((REPO / 'renovate.json').read_text())

    @staticmethod
    def _pyregex(pattern):
        # Renovate uses JS named groups (?<name>...); Python wants (?P<name>...).
        return re.compile(pattern.replace('(?<', '(?P<'))

    def _manager(self, needle):
        return next(m for m in self.CONFIG['customManagers'] if needle in m['description'])

    def test_every_git_pin_is_tracked(self):
        reqs = (REPO / 'ckan' / 'requirements-ext.txt').read_text()
        manager = self._manager('Git-pinned')
        found = set()
        for pattern in manager['matchStrings']:
            for match in self._pyregex(pattern).finditer(reqs):
                assert GIT_SHA.match(match.group('currentDigest'))
                found.add(match.group('depName'))
        git_lines = re.findall(r'git\+(https://github\.com/[^@]+)@', reqs)
        assert found == set(git_lines)

    def test_supercronic_tracked(self):
        dockerfile = (REPO / 'ckan' / 'Dockerfile').read_text()
        manager = self._manager('supercronic')
        assert self._pyregex(manager['matchStrings'][0]).search(dockerfile)

    def test_digest_pinning_enabled(self):
        rules = self.CONFIG['packageRules']
        assert any(r.get('pinDigests') for r in rules)
