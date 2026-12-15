# encoding: utf-8
"""Fixtures for the rewi_access tests (pytest-ckan).

CKAN is imported inside the fixtures, so the plain-Python tests in this
folder (config, governance merge, schema contract, geo) still run where
CKAN is not installed.

The ``world`` fixture builds the access matrix of architecture.md 6.4 E3:
one organization with a Viewer, a Data Manager and an Administrator, one
dataset per case (each with an uploaded file): every tier, a Public dataset
under embargo and a Public one whose embargo has ended (6.7). Then a
logged-in non-member, a sysadmin, three people holding a grant on every
dataset (one active, one expired and one revoked) and a person listed in
``project_members`` of the research project every dataset is linked to
(7.3; the Private dataset too: rewi_research's ``rewi_private_unlinked``,
not loaded here, refuses that link now, but one left from before the
upgrade must still not open the files). ``expected_download(user,
case)`` is the rule the tests check every channel against.
"""
import datetime
import os
from typing import Any, Dict

import pytest

from . import schema_fixture

#: rewi_access first: its templates must win over rewi_schemas' (both use
#: ckan_extends). datastore + datatables_view for E6, validation for E7,
#: activity for the governance trail. REWI_ACCESS_TEST_PLUGINS replaces the
#: list, e.g. to run this suite with the theme and research plugins loaded
#: as in production (the integration phase).
PLUGINS = os.environ.get('REWI_ACCESS_TEST_PLUGINS') or (
    'rewi_access rewi_schemas scheming_datasets validation activity '
    'datastore datatables_view')

TIERS = ('public', 'meta_only', 'private')
#: The datasets of the matrix: every tier, plus Public under embargo
#: (``rewi_embargo_until`` in the future) and Public after its embargo
#: ended (architecture.md 6.7).
CASES = TIERS + ('public_embargoed', 'public_embargo_ended')
#: case -> (tier, days from today to rewi_embargo_until, or None).
CASE_SETUP = {
    'public': ('public', None),
    'meta_only': ('meta_only', None),
    'private': ('private', None),
    'public_embargoed': ('public', 30),
    'public_embargo_ended': ('public', -1),
}
USERS = ('anonymous', 'non_member', 'grantee', 'expired_grantee',
         'revoked_grantee', 'project_member', 'viewer', 'data_manager',
         'administrator', 'sysadmin')
MEMBERS = ('viewer', 'data_manager', 'administrator')
#: The roles of the members, in CKAN's names (R22).
CAPACITY = {'viewer': 'member', 'data_manager': 'editor',
            'administrator': 'admin'}

CSV = b'a,b\n1,2\n3,4\n'


def expected_download(user: str, case: str) -> bool:
    """E3, written out independently of policy.py. An embargo suspends
    only "any logged-in user" of Public; grantees and project members
    download Restricted Access and embargoed Public data, never Private
    (client decision 2026-12-14)."""
    if user == 'anonymous':
        return False
    if user in MEMBERS or user == 'sysadmin':
        return True
    if case in ('public', 'public_embargo_ended'):
        return True
    if case in ('meta_only', 'public_embargoed'):
        return user in ('grantee', 'project_member')
    return False


def expected_visible(user: str, case: str) -> bool:
    """E1: metadata of Public and Restricted Access is public (R2), under
    embargo too; Private only for the organization (R21)."""
    if case != 'private':
        return True
    return user in MEMBERS or user == 'sysadmin'


def ckan_markers(*extra_markers):
    schemas, presets = schema_fixture.scheming_config()
    return [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        pytest.mark.ckan_config('ckanext.validation.run_on_create_async',
                                'true'),
        pytest.mark.ckan_config('ckanext.validation.run_on_update_async',
                                'true'),
        pytest.mark.ckan_config('ckan.auth.public_activity_stream_detail',
                                'false'),
        pytest.mark.ckan_config('ckan.datastore.sqlsearch.enabled',
                                'false'),
        pytest.mark.ckan_config('ckan.site_url', 'http://test.ckan.net'),
        pytest.mark.usefixtures('with_plugins', 'access_db', 'no_jobs'),
    ] + list(extra_markers)


HERE = os.path.dirname(os.path.abspath(__file__))
#: ckanext/rewi_schemas/migration/rewi_access: where CKAN 2.11's
#: _resolve_alembic_config looks for ``-p rewi_access`` (it trims the plugin
#: path back to ckanext/rewi_schemas/).
ACCESS_MIGRATIONS = os.path.join(
    os.path.dirname(os.path.dirname(HERE)), 'migration',
    'rewi_access', 'alembic.ini')


def access_alembic_ini():
    """Where ``ckan db upgrade -p rewi_access`` looks (falls back to the
    path in this source tree if CKAN resolves somewhere that does not
    exist, e.g. an unusual install layout)."""
    from ckan.cli.db import _resolve_alembic_config
    resolved = _resolve_alembic_config('rewi_access')
    return resolved if os.path.exists(resolved) else ACCESS_MIGRATIONS


def run_access_migrations(version='head', forward=True):
    import ckan.model as model
    original = model.repo._alembic_ini
    model.repo._alembic_ini = access_alembic_ini()
    try:
        if forward:
            model.repo.upgrade_db(version)
        else:
            model.repo.downgrade_db(version)
    finally:
        model.repo._alembic_ini = original


@pytest.fixture
def access_db(clean_db, clean_index, migrate_db_for):
    """Clean CKAN and DataStore databases with the activity, rewi_schemas,
    rewi_access and validation tables. The rewi_access alembic revision is
    applied for real, so this also tests it."""
    import ckanext.datastore.tests.helpers as ds_helpers
    from ckanext.datastore.backend.postgres import get_write_engine
    from sqlalchemy import orm

    session = orm.scoped_session(orm.sessionmaker(bind=get_write_engine()))
    ds_helpers.clear_db(session)
    migrate_db_for('activity')
    migrate_db_for('rewi_schemas')
    run_access_migrations()
    from ckanext.validation.model import create_tables
    create_tables()


@pytest.fixture
def no_jobs(monkeypatch):
    """No package-validation jobs (Redis); rewi_schemas' own tests cover
    them."""
    from ckanext.rewi_schemas.packages import jobs
    monkeypatch.setattr(jobs, 'enqueue_validation',
                        lambda *args, **kwargs: None)


@pytest.fixture
def mails(monkeypatch):
    """Capture ckan.lib.mailer.mail_user calls."""
    from ckan.lib import mailer
    sent = []

    def fake(recipient, subject, body, *args, **kwargs):
        sent.append({'to': recipient.name, 'subject': subject,
                     'body': body})

    monkeypatch.setattr(mailer, 'mail_user', fake)
    return sent


def site_context() -> Dict[str, Any]:
    """The site user, as jobs and the seed use. The activity plugin needs
    a real user behind every change (ckan.tests' default is an IP)."""
    from ckan.plugins import toolkit
    site_user = toolkit.get_action('get_site_user')({'ignore_auth': True},
                                                    {})
    return {'user': site_user['name'], 'ignore_auth': True}


def ctx(user: Any = None) -> Dict[str, Any]:
    """An action context for a user dict, a name, or None (anonymous)."""
    if isinstance(user, dict):
        user = user['name']
    return {'user': user or '', 'ignore_auth': False}


def dataset_data(org_id: str, tier: str, **kwargs: Any) -> Dict[str, Any]:
    data = {
        'name': kwargs.pop('name', None) or 'ds-{}-{}'.format(
            tier.replace('_', '-'), os.urandom(3).hex()),
        'title': 'Dataset ({})'.format(tier),
        'owner_org': org_id,
        'rewi_package_type': 'unvalidated',
        'rewi_unvalidated_ack': 'true',
        'rewi_access_tier': tier,
        'rewi_location_precision': 'county',
    }
    data.update(kwargs)
    return data


@pytest.fixture
def make_dataset(create_with_upload):
    """package_create (as the site user) plus one uploaded CSV file."""
    from ckan.tests import helpers

    def factory(org_id: str, tier: str, with_file: bool = True,
                **kwargs: Any) -> Dict[str, Any]:
        dataset = helpers.call_action('package_create', site_context(),
                                      **dataset_data(org_id, tier, **kwargs))
        if with_file:
            create_with_upload(CSV, 'data.csv', context=site_context(),
                               package_id=dataset['id'], name='data',
                               format='CSV')
        return helpers.call_action('package_show', id=dataset['id'])

    return factory


def add_grant(user_id: str, package_id: str, days: float = 30,
              revoked: bool = False, resource_id: str = None):
    import ckan.model as model
    from ckanext.rewi_schemas.access import model as am
    now = am.now()
    grant = am.AccessGrant(
        package_id=package_id, user_id=user_id, resource_id=resource_id,
        granted_at=now - datetime.timedelta(days=60),
        expires_at=now + datetime.timedelta(days=days),
        revoked_at=now - datetime.timedelta(days=1) if revoked else None)
    model.Session.add(grant)
    model.Session.commit()
    return grant


def add_project(org_id: str, member_names, partner_org_ids=()):
    """A research project row (type ``project``) listing ``member_names``
    in ``project_members``. Written directly: these tests do not load
    rewi_research, whose schema defines projects."""
    import json
    import ckan.model as model
    project = model.Package(name='project-' + os.urandom(3).hex(),
                            title='Test project', type='project',
                            owner_org=org_id, state='active')
    model.Session.add(project)
    model.Session.flush()
    project.extras['project_members'] = json.dumps(
        [{'user': name, 'role': 'Co-I'} for name in member_names])
    project.extras['partner_orgs'] = json.dumps(list(partner_org_ids))
    project.extras['rewi_access_tier'] = 'public'
    model.Session.commit()
    # Out of the search index: without rewi_research there is no project
    # page to link a listed project to.
    from ckan.lib.search import clear
    clear(project.id)
    return project


def embargo_date(days: int) -> str:
    from ckanext.rewi_schemas.access import embargo
    return (embargo.today_utc() + datetime.timedelta(days=days)).isoformat()


def set_embargo(package_id: str, until) -> None:
    """Store ``rewi_embargo_until`` directly: an ended embargo cannot be
    saved through the validator (the date must be in the future)."""
    import ckan.model as model
    from ckan.lib.search import rebuild
    pkg = model.Package.get(package_id)
    if until is None:
        pkg.extras.pop('rewi_embargo_until', None)
        pkg.extras.pop('rewi_embargo_reason', None)
    else:
        pkg.extras['rewi_embargo_until'] = until
        pkg.extras['rewi_embargo_reason'] = 'Paper under review'
    model.Session.commit()
    rebuild(package_id)


def make_embargoed_dataset(make_dataset, org_id: str, case: str,
                           **kwargs: Any) -> Dict[str, Any]:
    """A dataset of one matrix case (CASE_SETUP)."""
    from ckan.tests import helpers
    tier, days = CASE_SETUP[case]
    dataset = make_dataset(org_id, tier, **kwargs)
    if days is not None:
        set_embargo(dataset['id'], embargo_date(days))
        dataset = helpers.call_action('package_show', id=dataset['id'])
    return dataset


class World(object):
    """The matrix fixture: users by role name, datasets by tier."""

    def __init__(self, users, org, datasets, tokens):
        self.users = users
        self.org = org
        self.datasets = datasets
        self.tokens = tokens

    def user(self, kind: str):
        return self.users.get(kind)

    def name(self, kind: str):
        user = self.users.get(kind)
        return user['name'] if user else ''

    def resource(self, case: str) -> Dict[str, Any]:
        return self.datasets[case]['resources'][0]

    def headers(self, kind: str) -> Dict[str, str]:
        token = self.tokens.get(kind)
        return {'Authorization': token} if token else {}


@pytest.fixture
def world(make_dataset):
    from ckan.tests import factories

    users = {kind: factories.User(name='u-' + kind.replace('_', '-'))
             for kind in USERS if kind not in ('anonymous', 'sysadmin')}
    users['sysadmin'] = factories.Sysadmin(name='u-sysadmin')
    org = factories.Organization(users=[
        {'name': users[kind]['name'], 'capacity': CAPACITY[kind]}
        for kind in MEMBERS])
    project = add_project(org['id'], [users['project_member']['name']])
    datasets = {case: make_embargoed_dataset(make_dataset, org['id'], case,
                                             research_project=project.id)
                for case in CASES}
    for dataset in datasets.values():
        add_grant(users['grantee']['id'], dataset['id'])
        add_grant(users['expired_grantee']['id'], dataset['id'], days=-1)
        add_grant(users['revoked_grantee']['id'], dataset['id'],
                  revoked=True)
    tokens = {kind: factories.APIToken(user=user['name'])['token']
              for kind, user in users.items()}
    return World(users, org, datasets, tokens)
