# encoding: utf-8
"""Dataset comments under the access tiers (access/comments.py, E14).

ckanext-comments' own auth functions are open; these tests pin down the
rules rewi_access chains onto every one of them: who reads and writes a
thread per tier, NotFound for a PRIVATE thread, moderation by the
organization's Administrators, auto-approval of trusted authors, the
limits, the mail to Administrators and the audit rows.
"""
import pytest

pytest.importorskip('ckan.tests.factories')
pytest.importorskip('ckanext.comments')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.access import comments  # noqa: E402

from .conftest import PLUGINS, ckan_markers, ctx  # noqa: E402

pytestmark = ckan_markers(
    pytest.mark.ckan_config('ckan.plugins', PLUGINS + ' comments'),
    pytest.mark.ckan_config('ckanext.comments.require_approval', 'true'),
    pytest.mark.ckan_config(
        'ckanext.comments.moderator_checker',
        'ckanext.rewi_schemas.access.comments:is_moderator'),
    pytest.mark.ckan_config('ckanext.comments.approved_edits', 'false'),
    pytest.mark.ckan_config('ckanext.comments.approved_edits_by_author',
                            'false'),
    pytest.mark.ckan_config('rewi.comments.auto_approve_after', '3'),
    pytest.mark.ckan_config('rewi.comments.max_per_hour', '10'),
    pytest.mark.ckan_config('rewi.comments.max_length', '5000'),
    pytest.mark.usefixtures('comments_tables'),
)

TIERS = ('public', 'meta_only', 'private')


@pytest.fixture
def comments_tables(access_db, migrate_db_for):
    migrate_db_for('comments')


class World(object):

    def __init__(self, make_dataset):
        self.sysadmin = factories.Sysadmin()
        self.viewer = factories.User()
        self.manager = factories.User()
        self.admin = factories.User()
        self.other_admin = factories.User()
        self.outsider = factories.User()
        self.org = factories.Organization(users=[
            {'name': self.viewer['name'], 'capacity': 'member'},
            {'name': self.manager['name'], 'capacity': 'editor'},
            {'name': self.admin['name'], 'capacity': 'admin'}])
        self.other_org = factories.Organization(users=[
            {'name': self.other_admin['name'], 'capacity': 'admin'}])
        self.datasets = {tier: make_dataset(self.org['id'], tier,
                                            with_file=False)
                         for tier in TIERS}

    def post(self, user, tier, content='A question about the methods',
             **kwargs):
        return helpers.call_action(
            'comments_comment_create', ctx(user),
            subject_type='package', subject_id=self.datasets[tier]['id'],
            content=content, create_thread=True, **kwargs)

    def thread(self, user, tier):
        return helpers.call_action(
            'comments_thread_show', ctx(user), subject_type='package',
            subject_id=self.datasets[tier]['id'], include_comments=True,
            include_author=True, init_missing=True)


@pytest.fixture
def world(make_dataset):
    return World(make_dataset)


def _texts(thread):
    out = []
    for comment in thread['comments'] or []:
        out.append(comment['content'])
    return out


class TestReadAndWrite(object):

    @pytest.mark.parametrize('tier', ('public', 'meta_only'))
    def test_any_signed_in_user_reads_and_posts(self, world, tier):
        world.post(world.viewer, tier, content='From a member')
        world.post(world.outsider, tier, content='From an outsider')
        texts = _texts(world.thread(world.outsider, tier))
        assert 'From a member' in texts       # approved at once (member)
        assert 'From an outsider' in texts    # own draft
        # Another outsider sees only the approved comment.
        stranger = factories.User()
        assert _texts(world.thread(stranger, tier)) == ['From a member']

    @pytest.mark.parametrize('tier', TIERS)
    def test_signed_out_visitors_neither_read_nor_post(self, world, tier):
        world.post(world.viewer, tier)
        with pytest.raises((tk.NotAuthorized, tk.ObjectNotFound)):
            world.thread(None, tier)
        with pytest.raises((tk.NotAuthorized, tk.ObjectNotFound)):
            world.post(None, tier)

    def test_private_thread_is_not_found_for_non_members(self, world):
        posted = world.post(world.viewer, 'private', content='Internal')
        for user in (world.outsider, world.other_admin):
            with pytest.raises(tk.ObjectNotFound):
                world.thread(user, 'private')
            with pytest.raises(tk.ObjectNotFound):
                world.post(user, 'private')
            with pytest.raises(tk.ObjectNotFound):
                helpers.call_action('comments_comment_show', ctx(user),
                                    id=posted['id'])
        for user in (world.viewer, world.manager, world.admin,
                     world.sysadmin):
            assert _texts(world.thread(user, 'private')) == ['Internal']

    def test_private_thread_over_the_api(self, app, world):
        """ckanext-comments' actions take POST only."""
        world.post(world.viewer, 'private', content='Internal')
        body = {'subject_type': 'package',
                'subject_id': world.datasets['private']['id'],
                'include_comments': True}
        token = factories.APIToken(user=world.outsider['name'])['token']
        resp = app.post('/api/3/action/comments_thread_show', json=body,
                        headers={'Authorization': token}, status=404)
        assert 'Internal' not in resp.body
        # Signed out: hidden the same way as the dataset itself (E1).
        resp = app.post('/api/3/action/comments_thread_show', json=body,
                        status=404)
        assert 'Internal' not in resp.body

    def test_making_a_dataset_private_hides_its_discussion(self, world):
        world.post(world.viewer, 'public', content='Was public')
        assert 'Was public' in _texts(world.thread(world.outsider, 'public'))
        helpers.call_action('package_patch', ctx(world.admin),
                            id=world.datasets['public']['id'],
                            rewi_access_tier='private')
        with pytest.raises(tk.ObjectNotFound):
            world.thread(world.outsider, 'public')

    def test_only_dataset_threads(self, world):
        for subject_type, subject_id in (
                ('user', world.outsider['id']),
                ('group', world.org['id']),
                ('resource', 'no-such-resource')):
            with pytest.raises((tk.NotAuthorized, tk.ObjectNotFound)):
                helpers.call_action(
                    'comments_comment_create', ctx(world.outsider),
                    subject_type=subject_type, subject_id=subject_id,
                    content='x', create_thread=True)

    def test_other_record_types_are_refused(self, world, monkeypatch):
        monkeypatch.setattr(comments, 'package_types', lambda: ['paper'])
        with pytest.raises(tk.NotAuthorized):
            world.post(world.outsider, 'public')

    def test_comment_text_is_escaped_on_the_page(self, app, world):
        world.post(world.viewer, 'public',
                   content='<script>alert(1)</script>')
        token = factories.APIToken(user=world.outsider['name'])['token']
        body = app.get('/dataset/{}'.format(world.datasets['public']['name']),
                       headers={'Authorization': token}).body
        assert '<script>alert(1)</script>' not in body
        assert '&lt;script&gt;alert(1)&lt;/script&gt;' in body

    def test_author_details_leave_out_email(self, world):
        world.post(world.viewer, 'public')
        thread = world.thread(world.outsider, 'public')
        author = thread['comments'][0]['author']
        assert 'email' not in author or not author['email']
        assert 'apikey' not in author


class TestApproval(object):

    def test_member_and_sysadmin_comments_are_approved(self, world):
        assert world.post(world.viewer, 'public')['state'] == 'draft'
        # The action returns the stored draft; the signal approved it.
        for comment in world.thread(world.outsider, 'public')['comments']:
            assert comment['approved']
        world.post(world.sysadmin, 'public', content='Sysadmin note')
        assert 'Sysadmin note' in _texts(world.thread(world.outsider,
                                                      'public'))

    def test_outsider_waits_until_three_are_approved(self, world, mails):
        posted = []
        for n in range(4):
            posted.append(world.post(world.outsider, 'public',
                                     content='Outsider {}'.format(n)))
            if n < 3:
                helpers.call_action('comments_comment_approve',
                                    ctx(world.admin), id=posted[-1]['id'])
        stranger = factories.User()
        texts = _texts(world.thread(stranger, 'public'))
        assert texts == ['Outsider 0', 'Outsider 1', 'Outsider 2',
                         'Outsider 3']
        # The first three each mailed the organization's Administrator.
        pending = [m for m in mails if 'waiting for approval' in m['subject']]
        assert len(pending) == 3
        assert {m['to'] for m in pending} == {world.admin['name']}
        assert 'Outsider 0' in pending[0]['body']
        assert '#discussion' in pending[0]['body']

    def test_moderators(self, world):
        draft = world.post(world.outsider, 'public')
        for user in (world.viewer, world.manager, world.other_admin,
                     factories.User()):
            with pytest.raises(tk.NotAuthorized):
                helpers.call_action('comments_comment_approve', ctx(user),
                                    id=draft['id'])
        # A moderator sees the draft before approving it.
        assert _texts(world.thread(world.admin, 'public')) == [
            draft['content']]
        assert helpers.call_action('comments_comment_show', ctx(world.admin),
                                   id=draft['id'])['id'] == draft['id']
        helpers.call_action('comments_comment_approve', ctx(world.admin),
                            id=draft['id'])
        assert comments.is_moderator(world.sysadmin['name'])


class TestDeletion(object):

    def test_author_and_moderators_delete_in_any_state(self, world):
        from ckanext.rewi_schemas.access.model import Audit
        import ckan.model as model
        for remover in (world.outsider, world.admin, world.sysadmin):
            posted = world.post(world.outsider, 'public')
            helpers.call_action('comments_comment_approve',
                                ctx(world.admin), id=posted['id'])
            helpers.call_action('comments_comment_delete', ctx(remover),
                                id=posted['id'])
        rows = (model.Session.query(Audit)
                .filter(Audit.action == 'comment.delete').all())
        assert len(rows) == 3
        assert all(row.object_id == world.datasets['public']['id']
                   for row in rows)
        assert all('content' not in row.detail for row in rows)

    def test_others_cannot_delete(self, world):
        posted = world.post(world.viewer, 'public')
        for user in (world.outsider, world.manager, world.other_admin):
            with pytest.raises(tk.NotAuthorized):
                helpers.call_action('comments_comment_delete', ctx(user),
                                    id=posted['id'])

    def test_approved_comment_cannot_be_edited(self, world):
        posted = world.post(world.viewer, 'public')
        with pytest.raises(tk.NotAuthorized):
            helpers.call_action('comments_comment_update', ctx(world.viewer),
                                id=posted['id'], content='Changed')


class TestLimits(object):

    def test_length(self, world):
        with pytest.raises(tk.ValidationError):
            world.post(world.viewer, 'public', content='x' * 5001)

    def test_rate(self, world):
        for n in range(10):
            world.post(world.outsider, 'public', content='c{}'.format(n))
        with pytest.raises(tk.ValidationError):
            world.post(world.outsider, 'public')
        # Sysadmins are not limited.
        for n in range(11):
            world.post(world.sysadmin, 'public', content='s{}'.format(n))


class TestNotActivity(object):

    def test_comments_add_no_activity(self, world):
        before = helpers.call_action(
            'package_activity_list', ctx(world.sysadmin),
            id=world.datasets['public']['id'])
        world.post(world.viewer, 'public')
        after = helpers.call_action(
            'package_activity_list', ctx(world.sysadmin),
            id=world.datasets['public']['id'])
        assert len(after) == len(before)


class TestPage(object):

    def _get(self, app, world, tier, user=None):
        headers = {}
        if user is not None:
            headers['Authorization'] = factories.APIToken(
                user=user['name'])['token']
        return app.get('/dataset/{}'.format(world.datasets[tier]['name']),
                       headers=headers).body

    def test_signed_out_prompt(self, app, world):
        world.post(world.viewer, 'public', content='Hidden from visitors')
        body = self._get(app, world, 'public')
        assert 'data-testid="discussion-signin"' in body
        assert 'Hidden from visitors' not in body

    def test_signed_in_thread_and_form(self, app, world):
        world.post(world.viewer, 'public', content='Visible note')
        body = self._get(app, world, 'meta_only', world.outsider)
        assert 'data-testid="discussion"' in body
        assert 'comment-form' in body
        assert 'Request access' in body
        body = self._get(app, world, 'public', world.outsider)
        assert 'Visible note' in body

    def test_pending_label_for_the_author(self, app, world):
        world.post(world.outsider, 'public', content='Mine, waiting')
        body = self._get(app, world, 'public', world.outsider)
        assert 'Mine, waiting' in body
        assert 'data-testid="comment-pending"' in body

    def test_governance_shows_removals(self, app, world):
        posted = world.post(world.viewer, 'public')
        helpers.call_action('comments_comment_delete', ctx(world.admin),
                            id=posted['id'])
        result = helpers.call_action('rewi_governance_show',
                                     ctx(world.admin),
                                     id=world.datasets['public']['id'])
        titles = [entry['title'] for entry in result['entries']]
        assert 'Comment removed' in titles


def test_every_upstream_auth_function_is_chained():
    """A new upstream auth function would be open by default: fail until
    access/comments.py wraps it."""
    from ckanext.comments.logic import auth as upstream
    assert set(upstream.get_auth_functions()) == set(comments.CHAINED_AUTH)
    assert set(comments.get_auth_functions()) == set(comments.CHAINED_AUTH)
