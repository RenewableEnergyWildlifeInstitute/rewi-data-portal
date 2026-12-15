# encoding: utf-8
# ruff: noqa: F811 - pytest fixtures imported from the warehouse tests
"""Outside analysts' Warehouse access inside CKAN (architecture.md 6.7;
client decisions 2026-12-15): requests and their permissions, the one-time
password link (hash only, no password in any email), provisioning through
the gatekeeper, organization notices (once; at once on a first load),
revocation and expiry, the audit trail, the dashboard panel, and the
extract's scope and download authorisation.

Needs the Warehouse test database and the wh_provisioner test URL
(CKAN_TEST_REWI_WH_PROVISIONER_URL in deploy/compose.dev.yaml); skips
without them. Logins are cluster-wide: each test uses fresh ``wha_t…``
names and drops them at the end.
"""
import datetime
import hashlib
import os
import re
import uuid
import zipfile

import pytest

pytest.importorskip('ckan')

import sqlalchemy as sa  # noqa: E402

from ckanext.rewi_schemas.tests.warehouse.conftest import (  # noqa: E402,F401
    boundaries, registry_types, role_url, warehouse, wh_engines, wh_schema,
    wh_urls)
from ckanext.rewi_schemas.tests.warehouse import helpers as wh  # noqa: E402
from ckanext.rewi_schemas.tests.warehouse.test_ckan import (  # noqa: E402,F401
    ckan_db)

from .test_views import Browser, text  # noqa: E402

CAMTRAP = 'camtrap_dp_1_0_2'
PASSWORD = 'Seven tidy otters swim 42!'
PLUGINS = ('rewi_insights rewi_warehouse rewi_access rewi_schemas '
           'scheming_datasets validation activity')
LINK_RE = re.compile(r'/warehouse-access/password/([A-Za-z0-9_\-]+)')


def _markers():
    from ckanext.rewi_schemas.tests.access import schema_fixture
    schemas, presets = schema_fixture.scheming_config()
    markers = [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        pytest.mark.ckan_config('rewi.warehouse.gbif_enabled', 'false'),
        pytest.mark.ckan_config('rewi.insights.cache_seconds', '0'),
        pytest.mark.ckan_config('ckan.site_url', 'http://test.ckan.net'),
        pytest.mark.usefixtures('with_plugins', 'ckan_db', 'warehouse'),
    ]
    for role in ('owner', 'loader', 'mart', 'dossier'):
        if role_url(role):
            markers.append(pytest.mark.ckan_config(
                'rewi.warehouse.{}_url'.format(role), role_url(role)))
    return markers


pytestmark = _markers()


# -- fixtures ---------------------------------------------------------------------

@pytest.fixture
def provisioner():
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    if not gatekeeper.is_configured():
        pytest.skip('No wh_provisioner test URL (CKAN_TEST_REWI_WH_'
                    'PROVISIONER_URL)')
    url = gatekeeper.provisioner_url()
    assert url.rsplit('/', 1)[-1].endswith('_test')
    engine = gatekeeper.engine()
    yield engine
    engine.dispose()


@pytest.fixture
def mails(monkeypatch):
    from ckan.lib import mailer
    sent = []

    def fake(recipient, subject, body, *args, **kwargs):
        sent.append({'to': recipient.name, 'subject': subject,
                     'body': body})

    monkeypatch.setattr(mailer, 'mail_user', fake)
    return sent


@pytest.fixture
def queued(monkeypatch, tmp_path):
    """Jobs are recorded, not sent to Redis; tests run them as the evidence
    worker would. Extracts go to a temporary directory."""
    from ckanext.rewi_schemas.warehouse.analysts import config as cfg
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    calls = {'provision': [], 'end': [], 'extract': []}
    for kind in calls:
        monkeypatch.setattr(jobs, 'enqueue_' + kind,
                            lambda gid, k=kind: calls[k].append(gid))
    directory = tmp_path / 'extracts'
    monkeypatch.setattr(cfg, 'extract_dir', lambda: str(directory))
    calls['dir'] = directory
    return calls


@pytest.fixture
def world(warehouse, registry_types, boundaries, provisioner, mails, queued,
          tmp_path):
    """Three organizations (org3 has no data yet), a requester, another
    user, a sysadmin; A (org1) and D (org2) loaded and contributed."""
    from ckan.tests import factories
    from ckanext.rewi_schemas.warehouse import catalog, loader
    from ckanext.rewi_schemas.warehouse.config import Settings
    users = {name: factories.User(name='{}-{}'.format(
        name, uuid.uuid4().hex[:6]), email='{}@example.org'.format(name))
        for name in ('requester', 'other', 'admin1', 'member1', 'admin2',
                     'admin3')}
    users['sysadmin'] = factories.Sysadmin()
    orgs = {}
    for key, admin, member in (('org1', 'admin1', 'member1'),
                               ('org2', 'admin2', None),
                               ('org3', 'admin3', None)):
        members = [{'name': users[admin]['name'], 'capacity': 'admin'}]
        if member:
            members.append({'name': users[member]['name'],
                            'capacity': 'member'})
        orgs[key] = factories.Organization(users=members,
                                           title=key.upper())
    loader_engine = warehouse['loader']
    wh.add_facility(loader_engine, 'SOL-TX-0042', -100.44, 31.453)
    settings = Settings(storage_path=str(tmp_path), gbif_enabled=False)
    ids = {}

    def load(key, org_key):
        request = wh.make_request(registry_types, CAMTRAP,
                                  org_id=orgs[org_key]['id'])
        wh.mirror_request(loader_engine, request)
        result = loader.run_load(loader_engine, request, settings)
        assert result.status == 'succeeded', result.error
        ids[key] = request.package.id
        return request.package.id

    load('A', 'org1')
    load('D', 'org2')
    with loader_engine.begin() as conn:
        for org in orgs.values():
            catalog.upsert_organization(conn, org)
    made = []

    def login_name():
        name = 'wha_t{}'.format(uuid.uuid4().hex[:12])
        made.append(name)
        return name

    yield {'users': users, 'orgs': orgs, 'ids': ids, 'load': load,
           'login_name': login_name, 'provisioner': provisioner,
           'loader': loader_engine, 'owner': warehouse['owner'],
           'mails': mails, 'queued': queued}
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    for name in made:
        try:
            gatekeeper.drop_login(provisioner, name)
        except Exception:
            pass


def call(action, user=None, **data_dict):
    from ckan.tests import helpers as ckan_helpers
    context = {'user': user['name'] if user else '', 'ignore_auth': False}
    return ckan_helpers.call_action(action, context, **data_dict)


def _until(days=90):
    return (datetime.date.today() + datetime.timedelta(days=days)).isoformat()


def _ask(world, **extra):
    data = dict(full_name='Ana Analyst', institution='Uni of Somewhere',
                purpose='Collision risk models', wanted_until=_until(),
                terms_accepted=True)
    data.update(extra)
    return call('rewi_warehouse_access_request_create',
                world['users']['requester'], **data)


def _approve(world, req, **extra):
    data = dict(id=req['id'], decision='approve',
                login_name=world['login_name'](),
                org_ids=[world['orgs']['org1']['id']])
    data.update(extra)
    return call('rewi_warehouse_access_request_decide',
                world['users']['sysadmin'], **data)


def _token(world):
    links = [m for m in world['mails'] if LINK_RE.search(m['body'])]
    assert links, [m['subject'] for m in world['mails']]
    return LINK_RE.search(links[-1]['body']).group(1)


def _grant(grant_id):
    import ckan.model as model
    from ckanext.rewi_schemas.access import model as am
    model.Session.expire_all()
    return model.Session.query(am.WarehouseGrant).get(grant_id)


def _audit_actions(object_id=None):
    import ckan.model as model
    from ckanext.rewi_schemas.access import model as am
    query = model.Session.query(am.Audit).filter(
        am.Audit.action.like('warehouse_access.%'))
    if object_id:
        query = query.filter(am.Audit.object_id == object_id)
    return [(r.action, r.org_id, r.detail) for r in query.order_by(am.Audit.id)]


def _active_login(world, approved):
    """Approve -> set the password with the link -> the provisioning job."""
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    grant = approved['grant']
    call('rewi_warehouse_grant_set_password', world['users']['requester'],
         token=_token(world), password=PASSWORD, password_confirm=PASSWORD)
    assert world['queued']['provision'] == [grant['id']]
    assert jobs.provision_login(grant['id']) == 'created'
    return grant


def _connect(name, password=PASSWORD):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    url = sa.engine.make_url(gatekeeper.provisioner_url()).set(
        username=name, password=password)
    return sa.create_engine(url, poolclass=sa.pool.NullPool)


# -- requests and permissions -----------------------------------------------------

def test_any_confirmed_account_can_ask_and_only_sysadmins_decide(world):
    import ckan.model as model
    from ckan.plugins import toolkit
    users = world['users']
    with pytest.raises(toolkit.NotAuthorized):
        call('rewi_warehouse_access_request_create', None,
             full_name='x', institution='y', purpose='z',
             wanted_until=_until(), terms_accepted=True)
    no_email = model.User.get(users['other']['name'])
    no_email.email = ''
    model.Session.commit()
    with pytest.raises(toolkit.NotAuthorized):
        call('rewi_warehouse_access_request_create', users['other'],
             full_name='x', institution='y', purpose='z',
             wanted_until=_until(), terms_accepted=True)
    with pytest.raises(toolkit.ValidationError):
        call('rewi_warehouse_access_request_create', users['sysadmin'],
             full_name='x', institution='y', purpose='z',
             wanted_until=_until(), terms_accepted=True)

    req = _ask(world)
    assert req['status'] == 'pending' and req['terms_version']
    # Sysadmins are told; the request names no password or key.
    assert {m['to'] for m in world['mails']} == {users['sysadmin']['name']} \
        or users['sysadmin']['name'] in {m['to'] for m in world['mails']}
    with pytest.raises(toolkit.ValidationError):
        _ask(world)  # one pending request
    for who in ('requester', 'admin1', 'other'):
        with pytest.raises(toolkit.NotAuthorized):
            call('rewi_warehouse_access_request_decide', users[who],
                 id=req['id'], decision='deny', note='no')
    with pytest.raises(toolkit.NotAuthorized):
        call('rewi_warehouse_access_request_withdraw', users['admin1'],
             id=req['id'])
    # Lists: own only; all for sysadmins.
    assert [r['id'] for r in call('rewi_warehouse_access_request_list',
                                  users['requester'])] == [req['id']]
    assert call('rewi_warehouse_access_request_list', users['admin1'],
                all=True) == []
    assert req['id'] in [r['id'] for r in call(
        'rewi_warehouse_access_request_list', users['sysadmin'], all=True)]
    withdrawn = call('rewi_warehouse_access_request_withdraw',
                     users['requester'], id=req['id'])
    assert withdrawn['status'] == 'withdrawn'
    assert [a[0] for a in _audit_actions(req['id'])] == [
        'warehouse_access.request_create', 'warehouse_access.withdraw']


@pytest.mark.parametrize('field,value', [
    ('terms_accepted', False),
    ('purpose', ''),
    ('wanted_until', 'tomorrow'),
    ('wanted_until', (datetime.date.today() + datetime.timedelta(days=400))
     .isoformat()),
    ('ssh_public_key', '-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n'),
    ('ssh_public_key', 'ssh-ed25519 AAAAnotakey me@x'),
])
def test_request_validation(world, field, value):
    from ckan.plugins import toolkit
    with pytest.raises(toolkit.ValidationError) as info:
        _ask(world, **{field: value})
    assert field in info.value.error_dict


def test_ssh_key_is_checked_and_shown_to_sysadmins_only(world):
    import base64
    import struct
    blob = struct.pack('>I', 11) + b'ssh-ed25519' + struct.pack('>I', 32) + \
        os.urandom(32)
    key = 'ssh-ed25519 {} ana@laptop'.format(base64.b64encode(blob).decode())
    req = _ask(world, ssh_public_key=key)
    assert req['has_ssh_key'] and 'ssh_public_key' not in req
    own = call('rewi_warehouse_access_request_list',
               world['users']['requester'])[0]
    assert 'ssh_public_key' not in own
    admin = call('rewi_warehouse_access_request_list',
                 world['users']['sysadmin'], all=True)
    assert [r['ssh_public_key'] for r in admin if r['id'] == req['id']] == [
        key]


def test_deny_needs_a_reason_and_mails_it(world):
    from ckan.plugins import toolkit
    req = _ask(world)
    with pytest.raises(toolkit.ValidationError):
        call('rewi_warehouse_access_request_decide',
             world['users']['sysadmin'], id=req['id'], decision='deny')
    call('rewi_warehouse_access_request_decide', world['users']['sysadmin'],
         id=req['id'], decision='deny', note='Out of scope for REWI')
    mail = [m for m in world['mails']
            if m['to'] == world['users']['requester']['name']]
    assert mail and 'Out of scope for REWI' in mail[-1]['body']
    assert 'declined' in mail[-1]['body']


def test_approval_cannot_extend_the_period_or_reuse_a_login_name(world):
    from ckan.plugins import toolkit
    req = _ask(world, wanted_until=_until(30))
    with pytest.raises(toolkit.ValidationError) as info:
        _approve(world, req, expires_at=_until(60))
    assert 'expires_at' in info.value.error_dict
    with pytest.raises(toolkit.ValidationError) as info:
        _approve(world, req, login_name='postgres')
    assert 'login_name' in info.value.error_dict
    with pytest.raises(toolkit.ValidationError) as info:
        _approve(world, req, package_types=['no_such_type'])
    assert 'package_types' in info.value.error_dict


# -- the password link and the login ----------------------------------------------

def test_one_time_link_hash_only_and_no_password_anywhere(world):
    import ckan.model as model
    from ckan.plugins import toolkit
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    req = _ask(world)
    approved = _approve(world, req, expires_at=_until(20))
    grant_id = approved['grant']['id']
    name = approved['grant']['login_name']
    token = _token(world)
    stored = _grant(grant_id)
    assert stored.password_token_hash == hashlib.sha256(
        token.encode()).hexdigest()
    assert len(token) >= 40  # 32 random bytes
    row = model.Session.execute(sa.text(
        'SELECT row_to_json(g)::text FROM rewi_warehouse_grant g WHERE '
        'id = :i'), {'i': grant_id}).scalar()
    assert token not in row
    # Someone else's account cannot use the link.
    with pytest.raises(toolkit.NotAuthorized):
        call('rewi_warehouse_grant_set_password', world['users']['other'],
             token=token, password=PASSWORD, password_confirm=PASSWORD)
    with pytest.raises(toolkit.ValidationError) as info:
        call('rewi_warehouse_grant_set_password',
             world['users']['requester'], token=token, password='short',
             password_confirm='short')
    assert 'password' in info.value.error_dict

    _active_login(world, approved)
    # The link worked once.
    with pytest.raises(toolkit.ValidationError):
        call('rewi_warehouse_grant_set_password',
             world['users']['requester'], token=token, password=PASSWORD,
             password_confirm=PASSWORD)
    stored = _grant(grant_id)
    assert stored.provision_status == 'active'
    assert stored.pending_verifier is None and stored.password_token_hash \
        is None
    logins = {r['role_name']: r for r in gatekeeper.list_logins(
        world['provisioner'])}
    assert name in logins and logins[name]['valid_until'] is not None
    # Nowhere: no email, no audit row, no grant column holds the password.
    row = model.Session.execute(sa.text(
        'SELECT row_to_json(g)::text FROM rewi_warehouse_grant g WHERE '
        'id = :i'), {'i': grant_id}).scalar()
    assert PASSWORD not in row
    for mail in world['mails']:
        assert PASSWORD not in mail['body'] and PASSWORD not in \
            mail['subject']
    assert all(PASSWORD not in str(a) for a in _audit_actions())
    assert 'warehouse_access.login_created' in [a[0] for a in
                                               _audit_actions(grant_id)]
    ready = [m for m in world['mails'] if 'ready' in m['subject']]
    assert ready and name in ready[-1]['body']

    # The analyst connects, read-only, and sees org1's data only.
    engine = _connect(name)
    try:
        with engine.connect() as conn:
            seen = {str(r[0]) for r in conn.execute(sa.text(
                'SELECT DISTINCT package_id FROM camtrap.observation'))}
            catalog = {str(r[0]) for r in conn.execute(sa.text(
                'SELECT package_id FROM catalog.v_ext_package'))}
    finally:
        engine.dispose()
    assert seen == {world['ids']['A']}
    assert catalog == {world['ids']['A']}

    # A new link replaces the old; the new password works.
    call('rewi_warehouse_grant_password_link', world['users']['requester'],
         id=grant_id)
    new_token = _token(world)
    assert new_token != token
    call('rewi_warehouse_grant_set_password', world['users']['requester'],
         token=new_token, password=PASSWORD + 'x',
         password_confirm=PASSWORD + 'x')
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    assert jobs.provision_login(grant_id) == 'password_set'
    engine = _connect(name, PASSWORD + 'x')
    try:
        with engine.connect() as conn:
            assert conn.execute(sa.text('SELECT 1')).scalar() == 1
    finally:
        engine.dispose()


def test_download_only_grant_has_no_login_and_no_link(world):
    from ckan.plugins import toolkit
    req = _ask(world)
    approved = _approve(world, req, download_only=True, login_name='')
    grant = approved['grant']
    assert grant['download_only'] and grant['login_name'] is None
    assert grant['provision_status'] == 'none'
    assert not LINK_RE.search(world['mails'][-1]['body']) or \
        world['mails'][-1]['to'] != world['users']['requester']['name']
    with pytest.raises(toolkit.ValidationError):
        call('rewi_warehouse_grant_password_link',
             world['users']['requester'], id=grant['id'])


# -- organizations ----------------------------------------------------------------

def test_in_scope_organizations_are_told_once(world):
    from ckanext.rewi_schemas.warehouse.analysts import notify, sync
    users = world['users']
    req = _ask(world)
    approved = _approve(world, req)
    grant_id = approved['grant']['id']
    told = [m for m in world['mails'] if 'covering' in m['subject']]
    assert [m['to'] for m in told] == [users['admin1']['name']]
    body = told[0]['body']
    assert 'Ana Analyst' in body and 'Uni of Somewhere' in body and \
        'Collision risk models' in body
    # Not again: by hand, by the nightly sync.
    assert notify.notify_grant(grant_id) == []
    sync.catch_up_notices()
    assert len([m for m in world['mails'] if 'covering' in m['subject']]) \
        == 1
    notices = [a for a in _audit_actions(grant_id)
               if a[0] == 'warehouse_access.org_notified']
    assert [a[1] for a in notices] == [world['orgs']['org1']['id']]


def test_first_load_into_an_active_grant_tells_the_organization_at_once(
        world):
    """Decision 5: org3 had no data at approval; its first load in scope
    tells its Administrators straight away, once."""
    from ckanext.rewi_schemas.warehouse.analysts import notify
    users = world['users']
    req = _ask(world)
    approved = _approve(world, req, org_ids=[], package_types=[CAMTRAP])
    grant_id = approved['grant']['id']
    first = {m['to'] for m in world['mails'] if 'covering' in m['subject']}
    assert first == {users['admin1']['name'], users['admin2']['name']}
    org3 = world['orgs']['org3']['id']
    package_id = world['load']('E', 'org3')
    assert notify.after_load(package_id, org3) == [grant_id]
    assert notify.after_load(package_id, org3) == []
    told = [m for m in world['mails'] if 'covering' in m['subject'] and
            m['to'] == users['admin3']['name']]
    assert len(told) == 1 and 'just loaded' in told[0]['body']


def test_the_load_success_path_calls_the_notice(world, monkeypatch):
    from ckanext.rewi_schemas.warehouse import jobs as wh_jobs
    from ckanext.rewi_schemas.warehouse.analysts import notify
    import inspect
    source = inspect.getsource(wh_jobs._run)
    assert 'notify.after_load(' in source


# -- dashboard --------------------------------------------------------------------

def test_dashboard_panel_for_every_member(world, app):
    users = world['users']
    approved = _approve(world, _ask(world))
    org1 = world['orgs']['org1']
    for who in ('member1', 'admin1'):
        listed = call('rewi_warehouse_grant_list', users[who],
                      org_id=org1['id'], active_only=True)
        assert [g['id'] for g in listed] == [approved['grant']['id']]
        assert set(listed[0]) == {
            'id', 'analyst', 'institution', 'purpose', 'scope_lines',
            'granted_at', 'expires_at', 'active', 'ended', 'download_only'}
    from ckan.plugins import toolkit
    with pytest.raises(toolkit.NotAuthorized):
        call('rewi_warehouse_grant_list', users['admin2'], org_id=org1['id'])
    assert call('rewi_warehouse_grant_list', users['admin2'],
                org_id=world['orgs']['org2']['id']) == []
    page = Browser(app, users['member1']).get(
        '/organization/{}/dashboard'.format(org1['name']))
    assert page.status_code == 200
    body = text(page)
    assert 'data-testid="panel-warehouse-grants"' in body
    assert 'Ana Analyst' in body and 'Uni of Somewhere' in body
    assert approved['grant']['login_name'] not in body


# -- revoke and expiry ------------------------------------------------------------

def _build(world, grant_id):
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    call('rewi_warehouse_grant_extract_request', world['users']['requester'],
         id=grant_id)
    assert world['queued']['extract'] == [grant_id]
    assert jobs.build_extract(grant_id) == 'ready'
    return jobs.extract_path(_grant(grant_id))


def test_revoke_drops_login_and_extract(world):
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper, jobs
    approved = _approve(world, _ask(world))
    grant = _active_login(world, approved)
    path = _build(world, grant['id'])
    assert os.path.exists(path)
    call('rewi_warehouse_access_request_revoke', world['users']['sysadmin'],
         id=grant['id'], reason='Misuse')
    assert world['queued']['end'] == [grant['id']]
    result = jobs.end_grant(grant['id'])
    assert result == {'ended': True, 'dropped': True,
                      'extract_deleted': True}
    assert not os.path.exists(path)
    names = {r['role_name'] for r in gatekeeper.list_logins(
        world['provisioner'])}
    assert grant['login_name'] not in names
    stored = _grant(grant['id'])
    assert stored.provision_status == 'dropped' and \
        stored.extract_status == 'deleted'
    actions = [a[0] for a in _audit_actions(grant['id'])]
    assert 'warehouse_access.revoke' in actions and \
        'warehouse_access.login_dropped' in actions
    tunnel = [m for m in world['mails'] if 'SSH tunnel' in m['subject']]
    assert [m['to'] for m in tunnel] == [world['users']['sysadmin']['name']]
    assert any('Misuse' in m['body'] for m in world['mails']
               if m['to'] == world['users']['requester']['name'])


def test_nightly_sync_expires_and_cleans_up(world):
    import ckan.model as model
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper, sync
    approved = _approve(world, _ask(world))
    grant = _active_login(world, approved)
    path = _build(world, grant['id'])
    # A stray wha_ login no grant owns.
    stray = world['login_name']()
    gatekeeper.create_login(
        world['provisioner'], stray, gatekeeper.scram_verifier(PASSWORD),
        datetime.datetime.now(datetime.timezone.utc) +
        datetime.timedelta(days=5), {}, 'none')
    # A reminder first, then the end date passes.
    stored = _grant(grant['id'])
    stored.expires_at = datetime.datetime.now(datetime.timezone.utc) + \
        datetime.timedelta(days=3)
    model.Session.commit()
    assert sync.send_reminders(sync.am.now()) == 1
    assert sync.send_reminders(sync.am.now()) == 0
    stored = _grant(grant['id'])
    stored.expires_at = datetime.datetime.now(datetime.timezone.utc) - \
        datetime.timedelta(minutes=1)
    model.Session.commit()
    result = sync.sync()
    assert result['grants_expired'] == 1
    assert result['stray_logins_dropped'] >= 1
    assert result['gatekeeper'] == 'ok'
    names = {r['role_name'] for r in gatekeeper.list_logins(
        world['provisioner'])}
    assert grant['login_name'] not in names and stray not in names
    assert not os.path.exists(path)
    actions = [a[0] for a in _audit_actions(grant['id'])]
    assert 'warehouse_access.expire' in actions and \
        'warehouse_access.login_dropped' in actions
    again = sync.sync()
    assert again['grants_expired'] == 0 and again['ended_processed'] == 0


def test_undecided_requests_expire(world):
    import ckan.model as model
    from ckanext.rewi_schemas.access import lifecycle
    from ckanext.rewi_schemas.access import model as am
    req = _ask(world)
    row = model.Session.query(am.WarehouseAccessRequest).get(req['id'])
    row.created = am.now() - datetime.timedelta(days=61)
    model.Session.commit()
    assert lifecycle.expire()['warehouse_requests_expired'] == 1
    model.Session.expire_all()
    assert model.Session.query(am.WarehouseAccessRequest).get(
        req['id']).status == 'expired'


# -- extracts ---------------------------------------------------------------------

def test_extract_holds_only_the_scope_and_only_its_user_downloads(world,
                                                                  app):
    import ckan.model as model
    from ckanext.rewi_schemas.access import model as am
    users = world['users']
    approved = _approve(world, _ask(world), download_only=True,
                        login_name='')
    grant_id = approved['grant']['id']
    path = _build(world, grant_id)
    assert os.path.dirname(path) == str(world['queued']['dir'])
    assert re.match(r'^[0-9a-f]{32}\.zip$', os.path.basename(path))
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        for name in names:
            if name.endswith('.csv') and name != 'datasets.csv' and \
                    name != 'core.facility.csv':
                body = zf.read(name).decode()
                assert world['ids']['D'] not in body, name
        assert world['ids']['A'] in zf.read('datasets.csv').decode()
        assert world['ids']['D'] not in zf.read('datasets.csv').decode()

    url = '/warehouse-access/grant/{}/download'.format(grant_id)

    def fetch(user=None):
        browser = Browser(app, user)
        return browser.client.get(url, extra_environ=browser.environ)

    anon = fetch()  # the login page
    assert anon.headers['Content-Type'].startswith('text/html')
    assert fetch(users['other']).status_code == 404
    assert fetch(users['sysadmin']).status_code == 404
    response = fetch(users['requester'])
    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'application/zip'
    assert response.get_data()[:2] == b'PK'
    assert 'no-store' in response.headers['Cache-Control']
    model.Session.expire_all()
    assert model.Session.query(am.Audit).filter_by(
        action='warehouse_access.download', object_id=grant_id).count() == 1
    # Ended: no more downloads, and the file goes.
    call('rewi_warehouse_access_request_revoke', users['sysadmin'],
         id=grant_id)
    assert fetch(users['requester']).status_code == 403
    from ckanext.rewi_schemas.warehouse.analysts import jobs
    jobs.end_grant(grant_id)
    assert not os.path.exists(path)


def test_the_extract_job_uses_the_grants_scope(world, monkeypatch):
    """The job passes the grant's stored scope to extract.build, which the
    warehouse tests prove filters by ext_package_ids_for."""
    from ckanext.rewi_schemas.warehouse.analysts import extract, jobs
    seen = {}
    real = extract.build

    def spy(engine, scope, out_path, **kwargs):
        seen['scope'] = scope
        return real(engine, scope, out_path, **kwargs)

    monkeypatch.setattr(extract, 'build', spy)
    approved = _approve(world, _ask(world), download_only=True,
                        login_name='', state_fips=['48'],
                        package_types=[CAMTRAP])
    _build(world, approved['grant']['id'])
    assert seen['scope']['org_ids'] == [world['orgs']['org1']['id']]
    assert seen['scope']['state_fips'] == ['48']
    assert jobs.build_extract(approved['grant']['id']) == 'skipped'


# -- pages ------------------------------------------------------------------------

def test_pages(world, app):
    users = world['users']
    requester = Browser(app, users['requester'])
    form = requester.get('/warehouse-access/request')
    assert form.status_code == 200
    assert 'data-testid="warehouse-request-form"' in text(form)
    posted = requester.post('/warehouse-access/request', data={
        'full_name': 'Ana Analyst', 'institution': 'Uni',
        'purpose': 'Models', 'wanted_until': _until(),
        'terms_accepted': 'true'})
    assert posted.status_code == 302
    page = requester.get('/user/{}/warehouse-access'.format(
        users['requester']['name']))
    assert page.status_code == 200 and 'Models' in text(page)
    assert Browser(app, users['other']).get(
        '/user/{}/warehouse-access'.format(
            users['requester']['name'])).status_code == 403
    assert Browser(app, users['other']).get(
        '/ckan-admin/warehouse-access').status_code == 403
    admin = Browser(app, users['sysadmin'])
    queue = admin.get('/ckan-admin/warehouse-access')
    assert queue.status_code == 200
    assert 'data-testid="warehouse-request"' in text(queue)
    req = call('rewi_warehouse_access_request_list', users['requester'])[0]
    decided = admin.post(
        '/ckan-admin/warehouse-access/request/{}/decide'.format(req['id']),
        data={'decision': 'approve', 'login_name': world['login_name'](),
              'org_ids': world['orgs']['org1']['id'], 'year_from': '2020'})
    assert decided.status_code == 302
    grant = call('rewi_warehouse_grant_list', users['requester'])[0]
    assert grant['scope']['year_from'] == 2020
    token = _token(world)
    pw = requester.get('/warehouse-access/password/' + token)
    assert pw.status_code == 200 and 'warehouse-password-form' in text(pw)
    assert Browser(app, users['other']).get(
        '/warehouse-access/password/' + token).status_code == 403
    assert 'link-invalid' in text(requester.get(
        '/warehouse-access/password/' + 'x' * 43))
    done = requester.post('/warehouse-access/password/' + token, data={
        'password': PASSWORD, 'password_confirm': PASSWORD})
    assert done.status_code == 302
    assert world['queued']['provision'] == [grant['id']]
