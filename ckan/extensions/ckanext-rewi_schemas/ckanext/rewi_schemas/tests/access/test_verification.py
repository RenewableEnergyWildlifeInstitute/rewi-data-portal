# encoding: utf-8
"""Email verification of self-registered accounts (access/verification.py)
and the requester details on membership requests."""
import re

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.access import verification  # noqa: E402
from ckanext.rewi_schemas.access import model as am  # noqa: E402

from .conftest import ckan_markers, ctx  # noqa: E402

pytestmark = ckan_markers(
    pytest.mark.ckan_config('ckan.auth.create_user_via_web', 'true'),
    pytest.mark.ckan_config('WTF_CSRF_ENABLED', 'false'),
    pytest.mark.ckan_config('ckan.recaptcha.publickey', ''),
    pytest.mark.ckan_config('ckan.recaptcha.privatekey', ''))

LINK = re.compile(r'/account/verify/([A-Za-z0-9_-]+)')


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def mail_recipient(name, email, subject, body, **kwargs):
        sent.append({'to': email, 'subject': subject, 'body': body})
    monkeypatch.setattr('ckan.lib.mailer.mail_recipient', mail_recipient)
    monkeypatch.setattr('ckan.lib.mailer.mail_user',
                        lambda user, subject, body, **kw: sent.append(
                            {'to': user.email, 'subject': subject,
                             'body': body}))
    return sent


def _register(app, name, email='{}@example.org', password='Pa55word-long-1'):
    return app.post('/user/register', data={
        'name': name, 'fullname': name.title(), 'email': email.format(name),
        'password1': password, 'password2': password, 'save': ''},
        follow_redirects=False)


def _token(outbox, email):
    mail = [m for m in outbox if m["to"] == email][-1]
    return LINK.search(mail['body']).group(1)


class TestRegistration(object):

    def test_new_account_is_pending_until_verified(self, app, outbox):
        _register(app, 'newbie')
        user = model.User.get('newbie')
        assert user.state == 'pending'
        token = _token(outbox, 'newbie@example.org')
        stored = user.plugin_extras['rewi_access']['verify']
        assert token not in str(stored)  # only the hash is kept
        resp = app.post('/user/login', data={
            'login': 'newbie', 'password': 'Pa55word-long-1'},
            follow_redirects=False)
        assert 'Login failed' in resp.body or resp.status_code != 302 or \
            '/user/login' in resp.headers.get('Location', '')
        resp = app.get('/account/verify/' + token, follow_redirects=False)
        assert resp.status_code == 302
        user = model.User.get('newbie')
        assert user.state == 'active'
        assert 'rewi_access' not in (user.plugin_extras or {})
        audit = model.Session.query(am.Audit).filter(
            am.Audit.object_id == user.id).all()
        assert {a.action for a in audit} >= {'user.verification_sent',
                                             'user.email_verified'}

    def test_link_works_once(self, app, outbox):
        _register(app, 'once')
        token = _token(outbox, 'once@example.org')
        app.get('/account/verify/' + token)
        resp = app.get('/account/verify/' + token)
        assert 'data-status="invalid"' in resp.body

    def test_expired_link(self, app, outbox, monkeypatch):
        _register(app, 'late')
        token = _token(outbox, 'late@example.org')
        import datetime
        later = verification._now() + datetime.timedelta(hours=49)
        monkeypatch.setattr(verification, '_now', lambda: later)
        resp = app.get('/account/verify/' + token)
        assert 'data-status="expired"' in resp.body
        assert model.User.get('late').state == 'pending'

    def test_resend_replaces_the_link(self, app, outbox):
        _register(app, 'again')
        first = _token(outbox, 'again@example.org')
        resp = app.post('/account/verify-resend',
                        data={'email': 'AGAIN@example.org'})
        assert 'data-status="sent"' in resp.body
        second = _token(outbox, 'again@example.org')
        assert second != first
        assert 'invalid' in app.get('/account/verify/' + first).body
        app.get('/account/verify/' + second)
        assert model.User.get('again').state == 'active'

    def test_resend_reveals_nothing(self, app, outbox):
        factories.User(name='settled', email='settled@example.org')
        before = len(outbox)
        for email in ('settled@example.org', 'nobody@example.org'):
            resp = app.post('/account/verify-resend', data={'email': email})
            assert 'data-status="sent"' in resp.body
        assert len(outbox) == before

    def test_mail_failure_logs_the_link(self, app, monkeypatch):
        def broken(*args, **kwargs):
            raise RuntimeError('no SMTP')
        logged = []
        monkeypatch.setattr('ckan.lib.mailer.mail_recipient', broken)
        monkeypatch.setattr(verification.log, 'warning',
                            lambda msg, *args, **kw: logged.append(
                                msg % args))
        _register(app, 'offline')
        assert model.User.get('offline').state == 'pending'
        assert any('/account/verify/' in line for line in logged)
        assert verification.activate('offline')
        assert model.User.get('offline').state == 'active'

    @pytest.mark.ckan_config('rewi.access.email_verification', 'false')
    def test_can_be_switched_off(self, app, outbox):
        _register(app, 'trusted')
        assert model.User.get('trusted').state == 'active'


class TestOtherAccountsAreNotAsked(object):

    def test_sysadmin_created_and_factory_users_are_active(self, outbox):
        sysadmin = factories.Sysadmin()
        made = helpers.call_action(
            'user_create', {'user': sysadmin['name'], 'ignore_auth': False},
            name='byadmin', email='byadmin@example.org',
            password='Pa55word-long-1')
        assert made['state'] == 'active'
        assert factories.User()['state'] == 'active'
        assert not outbox


class TestMembershipRequestShowsTheRequester(object):

    def test_admins_see_email_and_account_age(self, app, outbox):
        admin = factories.User()
        org = factories.Organization(users=[
            {'name': admin['name'], 'capacity': 'admin'}])
        hopeful = factories.User(name='hopeful',
                                 email='hopeful@example.org')
        helpers.call_action('rewi_membership_request_create', ctx(hopeful),
                            org_id=org['id'], requested_role='member',
                            message='Please')
        rows = helpers.call_action('rewi_membership_request_list',
                                   ctx(admin), org_id=org['id'])
        assert rows[0]['user']['email'] == 'hopeful@example.org'
        assert rows[0]['user']['created']
        assert any('hopeful@example.org' in m['body'] for m in outbox)
        token = helpers.call_action('api_token_create', {
            'user': admin['name'], 'ignore_auth': True},
            user=admin['name'], name='t')['token']
        page = app.get('/organization/{}/membership-requests'.format(
            org['name']), headers={'Authorization': token})
        assert '&lt;hopeful@example.org&gt;' in page.body
        assert 'data-testid="requester-account"' in page.body
