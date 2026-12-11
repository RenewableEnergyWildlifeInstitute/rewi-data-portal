# encoding: utf-8
"""``ckan rewi-seed demo`` against a real CKAN (pytest-ckan).

Runs the seeder with the production schemas and the plugins whose actions
and validators it goes through (access, research, packages, validation),
without the Warehouse (``warehouse=False``; the catalog sync is covered by
the e2e suite). Package-validation jobs are not queued (no Redis needed).

    rewi-test /srv/app/src_extensions/ckanext-rewi_schemas/ckanext/\\
rewi_schemas/seed/tests
"""
import tempfile

import pytest

pytest.importorskip('ckan.tests.factories')
pytest.importorskip('ckanext.rewi_schemas.access.plugin')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402

from ckanext.rewi_schemas.seed import builder, plan  # noqa: E402

REAL_SCHEMAS = ' '.join(
    'ckanext.rewi_schemas:schemas/{}'.format(name) for name in
    ('rewi_dataset.json', 'rewi_project.json', 'rewi_paper.json'))
REAL_PRESETS = ('ckanext.scheming:presets.json '
                'ckanext.validation:presets.json '
                'ckanext.rewi_schemas:schemas/rewi_presets.json')
PLUGINS = ('rewi_access rewi_research rewi_schemas rewi_seed '
           'scheming_datasets validation activity')
STORAGE = tempfile.mkdtemp(prefix='rewi-seed-test-')
PASSWORDS = {'REWI_SEED_PASSWORD': 'demo-password-123'}


def _markers(enabled='true'):
    return [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', REAL_SCHEMAS),
        pytest.mark.ckan_config('scheming.presets', REAL_PRESETS),
        pytest.mark.ckan_config('ckanext.validation.run_on_create_async',
                                'true'),
        pytest.mark.ckan_config('ckanext.validation.run_on_update_async',
                                'true'),
        pytest.mark.ckan_config('ckan.storage_path', STORAGE),
        pytest.mark.ckan_config('ckan.site_url', 'http://test.ckan.net'),
        pytest.mark.ckan_config(builder.ENABLED_KEY, enabled),
        # ``app`` after with_plugins: resource dicts link to the
        # project_resource / paper_resource blueprints, which only an app
        # built with the plugins loaded has.
        pytest.mark.usefixtures('with_plugins', 'app', 'seed_db', 'no_jobs'),
    ]


pytestmark = _markers()


@pytest.fixture
def seed_db(clean_db, clean_index, migrate_db_for):
    from ckanext.rewi_schemas.tests.access.conftest import (
        run_access_migrations,
    )
    migrate_db_for('activity')
    migrate_db_for('rewi_schemas')
    run_access_migrations()
    from ckanext.validation.model import create_tables
    create_tables()
    from ckanext.rewi_schemas import registry
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def no_jobs(monkeypatch):
    from ckanext.rewi_schemas.packages import jobs
    monkeypatch.setattr(jobs, 'enqueue_validation',
                        lambda *args, **kwargs: None)


def seed(**kwargs):
    seeder = builder.Seeder(echo=lambda text: None, environ=PASSWORDS)
    return seeder.run(warehouse=False, **kwargs)


def show(name, user=None):
    context = {'user': user} if user else {'ignore_auth': True}
    return tk.get_action('package_show')(context, {'id': name})


def test_demo_creates_the_plan_and_is_idempotent():
    first = seed()
    assert not first.warnings, first.warnings
    assert not first.generated_passwords
    assert sorted(first.created['organization']) == sorted(
        o.name for o in plan.ORGS)
    assert sorted(first.created['user']) == sorted(u.name for u in plan.USERS)
    for kind, expected in (('project', plan.projects()),
                           ('dataset', plan.datasets()),
                           ('paper', plan.PAPERS)):
        assert sorted(first.created[kind]) == sorted(p.name for p in
                                                     expected), kind

    # Users, roles and the sysadmin.
    assert model.User.get(plan.SYSADMIN).sysadmin
    assert not model.User.get(plan.OUTSIDER).sysadmin
    for user in plan.USERS:
        for org, role in user.memberships:
            member = model.Session.query(model.Member).filter_by(
                group_id=model.Group.get(org).id, table_name='user',
                table_id=model.User.get(user.name).id,
                state='active').one()
            assert member.capacity == role
    assert model.User.get(plan.ADMIN_ALPHA).validate_password(
        PASSWORDS['REWI_SEED_PASSWORD'])

    # Tiers drive visibility; every planned file is there and validated.
    for item in plan.datasets():
        pkg = show(item.name)
        assert pkg['rewi_access_tier'] == item.tier
        assert pkg['private'] is (item.tier == plan.PRIVATE)
        assert pkg['rewi_package_type'] == item.package_type
        assert sorted(r['name'] for r in pkg['resources']) == sorted(
            r.name for r in item.resources)
        statuses = {r['name']: r.get('validation_status')
                    for r in pkg['resources']}
        if item.package_type == plan.UNVALIDATED:
            continue
        if item.expect_valid:
            assert set(statuses.values()) == {'success'}, (item.name,
                                                          statuses)
        else:
            # Broken on purpose (test_examples.py checks why). They arrive
            # as an import does, so validation is queued, not run inline
            # (the jobs are not run here).
            assert 'success' not in statuses.values(), (item.name, statuses)
    with pytest.raises(tk.ObjectNotFound):  # E1: hidden, not forbidden
        show(plan.MATRIX_DATASETS[plan.PRIVATE], plan.OUTSIDER)
    assert show(plan.MATRIX_DATASETS[plan.META_ONLY], plan.OUTSIDER)
    unvalidated = show(plan.UNVALIDATED_DATASET)
    assert unvalidated['rewi_package_validation_status'] == 'unvalidated'
    harvested = show(plan.HARVESTED_DATASET)
    assert harvested['rewi_harvest_source'] == plan.HARVEST_SOURCE
    paper = show(plan.PAPER_OPEN_ACCESS)
    assert paper['open_access'] is True and paper['resources']

    _check_access_state()

    # A second run changes nothing.
    again = seed()
    assert again.created == {}, again.created
    assert again.kept['dataset'] == len(plan.datasets())
    assert again.kept['grant'] == len(plan.GRANTS)
    _check_access_state()


def _check_access_state():
    from ckanext.rewi_schemas.access import model as am
    from ckanext.rewi_schemas.access import policy
    meta = model.Package.get(plan.MATRIX_DATASETS[plan.META_ONLY])
    resource = meta.resources[0]
    outsider = model.User.get(plan.OUTSIDER)
    expired = model.User.get(plan.MANAGER_BETA)
    assert policy.decide(outsider, resource).allowed
    assert not policy.decide(expired, resource).allowed
    grants = model.Session.query(am.AccessGrant).filter_by(
        package_id=meta.id).all()
    assert len(grants) == 2
    old = next(g for g in grants if g.user_id == expired.id)
    assert old.expires_at < am.now()
    assert am.pending_request(model.User.get(plan.ADMIN_BETA).id, meta.id)
    beta = model.Group.get(plan.BETA)
    assert am.pending_membership(outsider.id, beta.id)
    assert not policy.is_org_member(outsider, beta.id)  # R26
    audit = model.Session.query(am.Audit).filter_by(
        action='rewi_seed_grant_backdated', object_id=old.id).count()
    assert audit == 1


def test_reset_purges_and_recreates():
    seed()
    before = show(plan.MATRIX_DATASETS[plan.PUBLIC])['id']
    org_before = model.Group.get(plan.ALPHA).id
    summary = seed(reset=True)
    assert len(summary.created['purged package']) == len(
        plan.package_names())
    after = show(plan.MATRIX_DATASETS[plan.PUBLIC])['id']
    assert after != before
    assert model.Group.get(plan.ALPHA).id != org_before
    assert sorted(summary.created['dataset']) == sorted(
        d.name for d in plan.datasets())
    _check_access_state()


def test_tokens_replace_earlier_ones():
    seed()
    first = builder.issue_tokens()
    assert set(first) == {u.name for u in plan.USERS}
    second = builder.issue_tokens()
    for name in first:
        tokens = tk.get_action('api_token_list')(
            {'ignore_auth': True}, {'user_id': name})
        assert [t['name'] for t in tokens].count(builder.TOKEN_NAME) == 1
        assert first[name] != second[name]


def test_generated_passwords_when_env_is_empty():
    seeder = builder.Seeder(echo=lambda text: None, environ={})
    summary = seeder.run(warehouse=False)
    assert set(summary.generated_passwords) == {u.name for u in plan.USERS}
    name, password = next(iter(summary.generated_passwords.items()))
    assert model.User.get(name).validate_password(password)


@pytest.fixture
def disabled(ckan_config, with_plugins, monkeypatch):
    """Module markers win over function markers in pytest-ckan's
    ckan_config, so the switch is flipped directly."""
    monkeypatch.setitem(tk.config, builder.ENABLED_KEY, False)


@pytest.mark.usefixtures('disabled')
def test_refuses_unless_enabled():
    with pytest.raises(builder.SeedRefused):
        seed()
    with pytest.raises(builder.SeedRefused):
        builder.issue_tokens()
    assert model.Group.get(plan.ALPHA) is None


@pytest.mark.usefixtures('disabled')
def test_cli_refuses_unless_enabled(cli):
    from ckanext.rewi_schemas.seed import cli as seed_cli
    result = cli.invoke(seed_cli.rewi_seed, ['demo'])
    assert result.exit_code == 2
    assert 'rewi.seed.enabled' in result.output


def test_cli_plan_needs_no_database(cli):
    from ckanext.rewi_schemas.seed import cli as seed_cli
    result = cli.invoke(seed_cli.rewi_seed, ['plan'])
    assert result.exit_code == 0, result.output
    assert 'TX 6 studies' in result.output
    assert 'released' in result.output
