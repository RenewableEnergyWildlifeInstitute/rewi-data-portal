"""deploy/compose.yaml against architecture.md sections 3, 12 and 13 (R6, R30).

The architecture's container table is parsed out of docs/architecture.md
itself, so a change to either the document or the compose file that is not
mirrored in the other fails here rather than in a cost review.
"""
import re

import pytest
from conftest import (
    CKAN_SERVICES,
    DEFAULT_SERVICES,
    DEPLOY,
    FRAGMENT_DIR,
    load_yaml,
    parse_memory,
)

GB = 1024 ** 3


def _architecture_container_table(text):
    """{service: memory limit in bytes} from the section 3 container table."""
    section = text.split('## 3. Containers', 1)[1].split('\n## ', 1)[0]
    limits = {}
    for line in section.splitlines():
        match = re.match(r'\|\s*`([a-z0-9-]+)`\s*\|.*\|\s*([\d.]+)\s*(MB|GB)[^|]*\|\s*$', line)
        if match:
            name, number, unit = match.groups()
            limits[name] = int(float(number) * (1024 ** 2 if unit == 'MB' else GB))
    return limits


def _limit(service):
    return parse_memory(service['deploy']['resources']['limits']['memory'])


def _networks(service):
    nets = service.get('networks', [])
    return set(nets if isinstance(nets, list) else nets.keys())


def _volume_targets(service):
    """{target: source} for short-syntax volume entries."""
    targets = {}
    for entry in service.get('volumes', []):
        parts = entry.split(':')
        targets[parts[1]] = parts[0]
    return targets


def test_every_architecture_service_exists(services, architecture):
    expected = set(_architecture_container_table(architecture))
    assert expected, 'could not parse the container table in architecture.md'
    assert expected <= set(services)


@pytest.mark.parametrize('name', sorted(
    ['proxy', 'ckan', 'ckan-worker', 'ckan-worker-evidence', 'ckan-cron', 'harvest-gather',
     'harvest-fetch', 'solr', 'redis', 'db', 'app-solar-sim', 'app-spatcovext', 'r-batch',
     'backup']))
def test_memory_limit_matches_architecture(services, architecture, name):
    expected = _architecture_container_table(architecture)[name]
    assert _limit(services[name]) == expected


def test_idle_footprint_fits_16_gb(services):
    """The always-on services must fit the 16 GB launch VM (section 13) and
    `docker stats` at idle must stay under 16 GB: the sum of their hard limits
    is an upper bound on that."""
    total = sum(_limit(services[name]) for name in DEFAULT_SERVICES)
    assert total < 16 * GB, f'default services may use {total / GB:.2f} GB'


def test_peak_footprint_fits_32_gb_with_os_headroom(services):
    """Every service at once (apps-extra plus a running r-batch and backup)
    must leave the ~3 GB the architecture reserves for the OS on 32 GB."""
    total = sum(_limit(s) for s in services.values() if 'deploy' in s)
    assert total <= (32 - 3) * GB


def test_only_proxy_publishes_ports(services):
    publishing = {name for name, svc in services.items() if svc.get('ports')}
    assert publishing == {'proxy'}
    ports = {str(p).split(':')[-2] if p.count(':') else p for p in services['proxy']['ports']}
    assert {'80', '443'} <= ports


def test_no_expose_of_backing_services(services):
    for name in ('db', 'solr', 'redis'):
        assert 'ports' not in services[name]


@pytest.mark.parametrize('name,image', [
    ('proxy', 'caddy:2.10-alpine'),
    ('solr', 'ckan/ckan-solr:2.11-solr9-spatial'),
    ('redis', 'redis:7.4.11'),
    ('db', 'postgis/postgis:17-3.5'),
])
def test_third_party_images_pinned_by_tag_and_digest(services, name, image):
    ref = services[name]['image']
    tag, _, digest = ref.partition('@')
    assert tag == image
    assert re.fullmatch(r'sha256:[0-9a-f]{64}', digest), f'{name} is not pinned by digest'


def test_ckan_services_share_one_image(services):
    images = {services[name]['image'] for name in CKAN_SERVICES}
    assert images == {'rewi/ckan:${REWI_IMAGE_TAG:-local}'}
    assert services['ckan']['build']['context'] == '../ckan'


@pytest.mark.parametrize('name,command', [
    ('ckan-worker', ['ckan', 'jobs', 'worker', 'default']),
    ('ckan-worker-evidence', ['ckan', 'jobs', 'worker', 'evidence']),
    ('harvest-gather', ['ckan', 'harvester', 'gather-consumer']),
    ('harvest-fetch', ['ckan', 'harvester', 'fetch-consumer']),
])
def test_worker_commands(services, name, command):
    cmd = services[name]['command']
    # Every non-web process goes through rewi-run.sh (same config + checks).
    assert cmd[0] == '/usr/local/lib/rewi/rewi-run.sh'
    assert cmd[1:] == command


def test_cron_runs_supercronic_on_the_mounted_crontab(services):
    cron = services['ckan-cron']
    assert 'supercronic' in cron['command']
    assert cron['command'][-1] == '/srv/app/cron/crontab'
    assert _volume_targets(cron)['/srv/app/cron'] == './cron'


def test_only_the_web_service_migrates(services):
    for name, svc in services.items():
        env = svc.get('environment') or {}
        flag = env.get('CKAN_RUN_MIGRATIONS') if isinstance(env, dict) else None
        if name == 'ckan':
            assert flag == 'true'
        else:
            assert flag in (None, 'false'), f'{name} must not run migrations'


@pytest.mark.parametrize('name', sorted(CKAN_SERVICES))
def test_ckan_storage_mounted_in_every_ckan_container(services, name):
    assert _volume_targets(services[name]).get('/var/lib/ckan') == 'ckan_storage'


def test_volumes(compose):
    assert set(compose['volumes']) == {
        'pg_data', 'solr_data', 'ckan_storage', 'r_cache', 'models', 'caddy_data'}


@pytest.mark.parametrize('network,members', [
    ('web', {'proxy', 'ckan', 'app-solar-sim', 'app-spatcovext'}),
    ('ckan', CKAN_SERVICES | {'solr', 'redis'}),
    ('db', CKAN_SERVICES | {'app-solar-sim', 'r-batch', 'backup', 'restore', 'db'}),
])
def test_network_membership(services, network, members):
    """Architecture section 3 network table. app-spatcovext is the one
    documented exception on `db`: its registry entry says db_role none."""
    actual = {name for name, svc in services.items() if network in _networks(svc)}
    assert actual == members


def test_db_reachable_only_on_db_network(services):
    assert _networks(services['db']) == {'db'}


def test_profiles(services):
    assert services['app-spatcovext']['profiles'] == ['apps-extra']
    assert services['r-batch']['profiles'] == ['batch']
    assert services['backup']['profiles'] == ['batch']
    for name in DEFAULT_SERVICES:
        assert 'profiles' not in services[name], f'{name} must start by default'


def test_r_batch(services):
    batch = services['r-batch']
    assert batch['image'] == 'rewi/r-batch:${REWI_IMAGE_TAG:-local}'
    assert batch['build']['context'] == '../apps/jobs'
    assert batch['build']['additional_contexts'] == {'rewicov': '../apps/spatcovext'}
    assert batch['entrypoint'] == ['Rscript']
    targets = _volume_targets(batch)
    assert targets['/cache'] == 'r_cache'
    assert targets['/models'] == 'models'
    assert batch['environment']['PGUSER'] == 'wh_trainer'


def test_r_batch_release_rule_matches_insights(services):
    """fit_sim_model.R must release a species exactly when the dashboards
    would show its cell (architecture.md 10.2 and 10.6)."""
    ini = (FRAGMENT_DIR / '70-insights.ini').read_text()
    values = dict(re.findall(r'^rewi\.insights\.(min_\w+)\s*=\s*(\d+)', ini, re.MULTILINE))
    env = services['r-batch']['environment']
    assert env['REWI_MIN_STUDIES'] == values['min_studies']
    assert env['REWI_MIN_OWNERS'] == values['min_owners']


def test_apps(services):
    sim = services['app-solar-sim']
    assert sim['build']['context'] == '../apps/solar-camtrap-sim'
    assert sim['build']['additional_contexts'] == {'rewicov': '../apps/spatcovext'}
    assert sim['image'].startswith('rewi/solar-camtrap-sim:')
    # Apps read the Warehouse only as wh_app (architecture.md 1.4).
    assert sim['environment']['PGUSER'] == 'wh_app'
    assert services['app-spatcovext']['build']['context'] == '../apps/spatcovext'


def test_backup_image_and_mounts(services):
    backup = services['backup']
    assert backup['build']['dockerfile'] == 'backup/Dockerfile'
    targets = _volume_targets(backup)
    assert targets['/data/ckan_storage'] == 'ckan_storage'
    assert targets['/data/models'] == 'models'
    # Backups read; only the separate restore service may write volumes.
    assert all(v.endswith(':ro') for v in backup['volumes'])
    dockerfile = (DEPLOY / 'backup' / 'Dockerfile').read_text()
    assert re.search(r'^FROM postgres:17-alpine@sha256:[0-9a-f]{64}$', dockerfile, re.MULTILINE)
    assert 'restic' in dockerfile


def test_backing_service_settings(services):
    assert services['solr']['environment']['SOLR_JAVA_MEM'] == '-Xms512m -Xmx1g'
    assert 'shared_buffers=1GB' in services['db']['command']
    redis_cmd = services['redis']['command']
    # Job queues must never be silently evicted.
    assert redis_cmd[redis_cmd.index('--maxmemory-policy') + 1] == 'noeviction'


@pytest.mark.parametrize('name,needle', [
    ('ckan', '/api/3/action/status_show'),
    ('solr', '/admin/ping'),
    ('db', 'pg_isready'),
    ('redis', 'ping'),
])
def test_healthchecks(services, name, needle):
    test = services[name]['healthcheck']['test']
    assert needle in ' '.join(test)


def test_logs_are_capped(services):
    for name, svc in services.items():
        opts = svc['logging']['options']
        assert (opts['max-size'], opts['max-file']) == ('20m', '5'), name


def test_every_ini_placeholder_is_passed_to_ckan_containers(compose):
    """CKAN dies at load time on a %(CKAN_X)s it cannot resolve. Every fragment
    (all components') may only use variables x-ckan-env provides."""
    env = compose['x-ckan-env']
    used = set()
    for fragment in FRAGMENT_DIR.glob('*.ini'):
        used |= set(re.findall(r'%\((CKAN_[A-Za-z0-9_]+)\)s', fragment.read_text()))
    assert used, 'no placeholders found; did the fragment directory move?'
    missing = used - set(env)
    assert not missing, f'add to x-ckan-env in deploy/compose.yaml: {sorted(missing)}'


def test_no_scheming_keys_in_any_environment(compose, compose_dev):
    for doc in (compose, compose_dev):
        for svc in doc['services'].values():
            env = svc.get('environment') or {}
            names = env if isinstance(env, dict) else [e.split('=')[0] for e in env]
            assert not [n for n in names if 'SCHEMING' in n.upper()]


def test_every_compose_variable_documented_in_env_example():
    """Each ${VAR} interpolated in any compose file must be in .env.example,
    which is the operator's only list of settings."""
    documented = set(re.findall(r'^#?\s*([A-Z][A-Z0-9_]*)=', (DEPLOY / '.env.example').read_text(), re.MULTILINE))
    # Set by deploy/bin/lib.sh / the Makefile, not by the operator.
    internal = {'REWI_ENV_FILE'}
    for path in DEPLOY.glob('compose*.yaml'):
        used = set(re.findall(r'\$\{([A-Z][A-Z0-9_]*)', path.read_text()))
        missing = used - documented - internal
        assert not missing, f'{path.name}: document in deploy/.env.example: {sorted(missing)}'


def test_db_receives_every_password_initdb_reads(services):
    initdb = (DEPLOY / 'postgres' / 'initdb')
    wanted = set()
    for script in initdb.glob('*.sql'):
        wanted |= set(re.findall(r'\\set env_name (\w+)', script.read_text()))
        wanted |= set(re.findall(r'\\getenv \w+ (\w+)', script.read_text()))
    assert wanted
    assert wanted <= set(services['db']['environment'])


class TestDevOverlay:
    def test_ckan_dev_base_image(self, compose_dev):
        arg = compose_dev['services']['ckan']['build']['args']['CKAN_BASE_IMAGE']
        assert arg.startswith('ckan/ckan-dev:2.11.6-py3.10@sha256:')

    def test_extension_bind_mounted(self, compose_dev):
        target = '/srv/app/src_extensions/ckanext-rewi_schemas'
        for name in CKAN_SERVICES:
            mounts = compose_dev['services'][name]['volumes']
            assert f'../ckan/extensions/ckanext-rewi_schemas:{target}' in mounts, name

    def test_test_databases_only_in_dev(self, compose, compose_dev):
        assert compose['services']['db']['environment']['REWI_CREATE_TEST_DBS'] \
            == '${REWI_CREATE_TEST_DBS:-false}'
        assert compose_dev['services']['db']['environment']['REWI_CREATE_TEST_DBS'] == 'true'
        for key, value in compose_dev['x-test-env'].items():
            if value.startswith('postgresql://'):
                assert value.rsplit('/', 1)[1].endswith('_test'), key


def test_staging_overlay_only_adds_config_mount():
    """Staging is production plus the seed overlay: a config mount, and the
    demo-user password for `make seed` on the ckan service only."""
    staging = load_yaml(DEPLOY / 'compose.staging.yaml')
    for name, svc in staging['services'].items():
        expected = {'volumes', 'environment'} if name == 'ckan' else {'volumes'}
        assert set(svc) == expected, name
        assert svc['volumes'] == ['./config/staging:/srv/app/config/ckan.ini.local.d:ro']
    assert staging['services']['ckan']['environment'] == {
        'REWI_SEED_PASSWORD': '${REWI_SEED_PASSWORD:-}'}


def test_seed_password_never_reaches_production(compose):
    for name, svc in compose['services'].items():
        assert 'REWI_SEED_PASSWORD' not in (svc.get('environment') or {}), name


def test_provisioner_credentials_only_in_evidence_worker_and_cron(compose, compose_dev):
    """wh_provisioner can create and drop analyst logins (architecture.md
    1.4): only ckan-worker-evidence and ckan-cron get it, never the web
    process or the shared x-ckan-env."""
    key = 'CKAN_REWI_WH_PROVISIONER_URL'
    assert key not in compose['x-ckan-env']
    holders = {name for name, svc in compose['services'].items()
               if key in (svc.get('environment') or {})}
    assert holders == {'ckan-worker-evidence', 'ckan-cron'}
    for name in holders:
        url = compose['services'][name]['environment'][key]
        assert url.startswith('postgresql://wh_provisioner:'), name
        assert url.endswith('@db:5432/rewi_evidence'), name
    # The dev overlay passes only the *test* database URL, for rewi-test.
    for name, svc in compose_dev['services'].items():
        assert key not in (svc.get('environment') or {}), name
    assert compose_dev['x-test-env']['CKAN_TEST_REWI_WH_PROVISIONER_URL'].endswith(
        '/rewi_evidence_test')
