# encoding: utf-8
"""Embargo (architecture.md 6.7; client decision 2026-12-14): the fields
and their validator."""
import datetime
import os

import pytest

from ckanext.rewi_schemas.access import embargo

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .conftest import ckan_markers, ctx, dataset_data  # noqa: E402


def _day(offset: int) -> str:
    return (embargo.today_utc() + datetime.timedelta(days=offset)).isoformat()


# -- pure functions -------------------------------------------------------------

class TestDates(object):

    def test_released_at_midnight_utc_on_the_date(self):
        day = datetime.date(2027, 3, 1)
        assert embargo.is_embargoed('2027-03-02', today=day)
        assert not embargo.is_embargoed('2027-03-01', today=day)
        assert not embargo.is_embargoed(None, today=day)
        assert not embargo.is_embargoed('nonsense', today=day)

    def test_until_of_dict_reads_fields_and_extras(self):
        assert embargo.until_of_dict({'rewi_embargo_until': '2030-01-01'}) \
            == '2030-01-01'
        assert embargo.until_of_dict({'extras': [
            {'key': 'rewi_embargo_until', 'value': '2030-01-01'}]}) == \
            '2030-01-01'
        assert embargo.until_of_dict({}) is None
        assert embargo.until_of_dict(None) is None

    @pytest.mark.parametrize('old, new, action', [
        (None, '2030-01-01', embargo.SET),
        ('2030-01-01', '2030-06-01', embargo.EXTEND),
        ('2030-06-01', '2030-01-01', embargo.SHORTEN),
        ('2030-01-01', None, embargo.LIFT),
        ('2030-01-01', '2030-01-01', None),
        # A date that has passed is no embargo.
        ('2020-01-01', '2030-01-01', embargo.SET),
        ('2020-01-01', None, None),
        (None, None, None),
    ])
    def test_change_action(self, old, new, action):
        today = datetime.date(2026, 12, 14)
        assert embargo.change_action(old, new, today) == action


# -- the validator, through package_create / package_patch -----------------------

@pytest.fixture
def owner():
    return factories.User()


@pytest.fixture
def org(owner):
    return factories.Organization(users=[
        {'name': owner['name'], 'capacity': 'editor'}])


def _create(user, org, tier='public', context=None, **kwargs):
    context = dict(ctx(user), **(context or {}))
    return helpers.call_action('package_create', context,
                               **dataset_data(org['id'], tier, **kwargs))


def _patch(user, package_id, context=None, **kwargs):
    context = dict(ctx(user), **(context or {}))
    helpers.call_action('package_patch', context, id=package_id, **kwargs)
    return helpers.call_action('package_show', id=package_id)


class TestValidator(object):
    pytestmark = ckan_markers()

    def test_set_with_reason(self, owner, org):
        dataset = _create(owner, org, rewi_embargo_until=_day(30),
                          rewi_embargo_reason='Paper under review')
        assert dataset['rewi_embargo_until'] == _day(30)
        assert dataset['rewi_embargo_reason'] == 'Paper under review'

    def test_no_embargo_by_default(self, owner, org):
        dataset = _create(owner, org)
        assert not dataset.get('rewi_embargo_until')
        assert not dataset.get('rewi_embargo_reason')

    def test_reason_optional(self, owner, org):
        """Client decision 2026-12-15: the reason is a note, not a
        requirement."""
        dataset = _create(owner, org, rewi_embargo_until=_day(30))
        assert dataset['rewi_embargo_until'] == _day(30)
        assert not dataset.get('rewi_embargo_reason')
        blank = _create(owner, org, rewi_embargo_until=_day(30),
                        rewi_embargo_reason='   ')
        assert not blank.get('rewi_embargo_reason')

    @pytest.mark.parametrize('offset', [0, -1, -400])
    def test_date_must_be_in_the_future(self, owner, org, offset):
        with pytest.raises(tk.ValidationError) as err:
            _create(owner, org, rewi_embargo_until=_day(offset),
                    rewi_embargo_reason='Why not')
        assert 'rewi_embargo_until' in err.value.error_dict

    def test_bad_date(self, owner, org):
        with pytest.raises(tk.ValidationError) as err:
            _create(owner, org, rewi_embargo_until='next spring',
                    rewi_embargo_reason='Why not')
        assert 'rewi_embargo_until' in err.value.error_dict

    def test_change_needs_a_future_date_only(self, owner, org):
        dataset = _create(owner, org, rewi_embargo_until=_day(30),
                          rewi_embargo_reason='Paper under review')
        # The stored reason still stands for a new date.
        changed = _patch(owner, dataset['id'], rewi_embargo_until=_day(60))
        assert changed['rewi_embargo_until'] == _day(60)
        assert changed['rewi_embargo_reason'] == 'Paper under review'
        # The reason may be cleared while the embargo stays.
        cleared = _patch(owner, dataset['id'], rewi_embargo_until=_day(90),
                         rewi_embargo_reason='')
        assert cleared['rewi_embargo_until'] == _day(90)
        assert not cleared.get('rewi_embargo_reason')
        with pytest.raises(tk.ValidationError) as err:
            _patch(owner, dataset['id'], rewi_embargo_until=_day(-1))
        assert 'rewi_embargo_until' in err.value.error_dict

    def test_an_ended_embargo_does_not_block_later_saves(self, owner, org):
        """A date kept as stored is not checked again."""
        import ckan.model as model
        dataset = _create(owner, org, rewi_embargo_until=_day(30),
                          rewi_embargo_reason='Paper under review')
        pkg = model.Package.get(dataset['id'])
        pkg.extras['rewi_embargo_until'] = _day(-3)
        model.Session.commit()
        edited = _patch(owner, dataset['id'], notes='Edited')
        assert edited['rewi_embargo_until'] == _day(-3)
        assert edited['notes'] == 'Edited'

    def test_clearing_lifts_and_drops_the_reason(self, owner, org):
        dataset = _create(owner, org, rewi_embargo_until=_day(30),
                          rewi_embargo_reason='Paper under review')
        lifted = _patch(owner, dataset['id'], rewi_embargo_until='')
        assert not lifted.get('rewi_embargo_until')
        assert not lifted.get('rewi_embargo_reason')

    def test_harvested_records_are_not_checked(self, owner, org):
        from ckanext.rewi_schemas.dcat.validators import HARVEST_CONTEXT_FLAG
        dataset = _create(owner, org, rewi_embargo_until=_day(-10),
                          rewi_harvest_source='https://example.org/dcat',
                          context={HARVEST_CONTEXT_FLAG: True})
        assert dataset['rewi_embargo_until'] == _day(-10)


# -- audit and governance --------------------------------------------------------

def _embargo_audit(package_id):
    import ckan.model as model
    from ckanext.rewi_schemas.access import model as am
    model.Session.expire_all()
    return [(row.action, row.detail) for row in model.Session.query(am.Audit)
            .filter(am.Audit.object_id == package_id,
                    am.Audit.action.like('dataset.embargo%'))
            .order_by(am.Audit.id)]


class TestAudit(object):
    pytestmark = ckan_markers()

    def test_set_extend_shorten_lift(self, owner, org):
        dataset = _create(owner, org, rewi_embargo_until=_day(30),
                          rewi_embargo_reason='Paper under review')
        _patch(owner, dataset['id'], rewi_embargo_until=_day(60),
               rewi_embargo_reason='Revisions')
        _patch(owner, dataset['id'], rewi_embargo_until=_day(45))
        _patch(owner, dataset['id'], notes='No embargo change')
        _patch(owner, dataset['id'], rewi_embargo_until='')
        assert _embargo_audit(dataset['id']) == [
            (embargo.SET, {'old': None, 'new': _day(30),
                           'reason': 'Paper under review'}),
            (embargo.EXTEND, {'old': _day(30), 'new': _day(60),
                              'reason': 'Revisions'}),
            (embargo.SHORTEN, {'old': _day(60), 'new': _day(45),
                               'reason': 'Revisions'}),
            (embargo.LIFT, {'old': _day(45), 'new': None,
                            'reason': 'Revisions'}),
        ]

    def test_set_without_a_reason(self, owner, org):
        dataset = _create(owner, org, rewi_embargo_until=_day(30))
        assert _embargo_audit(dataset['id']) == [
            (embargo.SET, {'old': None, 'new': _day(30), 'reason': None})]

    def test_set_on_an_existing_dataset_and_governance_labels(self, owner,
                                                               org):
        import ckan.model as model
        from ckanext.rewi_schemas.access import governance
        dataset = _create(owner, org, tier='meta_only')
        _patch(owner, dataset['id'], rewi_embargo_until=_day(10),
               rewi_embargo_reason='Thesis')
        assert [a for a, _d in _embargo_audit(dataset['id'])] == [
            embargo.SET]
        entries = governance.audit_entries(model.Package.get(dataset['id']),
                                           50)
        assert 'Embargo set' in {e['title'] for e in entries}
        for action in (embargo.SET, embargo.EXTEND, embargo.SHORTEN,
                       embargo.LIFT, embargo.ENDED):
            assert action in governance.AUDIT_TITLES


class TestAuditKeepsResourceList(object):
    """The package_update subscriber runs inside resource_create, before
    CKAN stores the upload under ``context['package'].resources[-1].id``.
    Expiring the whole package there reloaded ``resources_all`` without an
    ORDER BY, and uploads landed on other resources' paths (seed of
    2026-12-15: demo-solar-tortoise lost taxa and survey_covariates)."""
    pytestmark = ckan_markers()

    def test_subscriber_leaves_the_resource_list_loaded(self, owner, org):
        import sqlalchemy as sa
        import ckan.model as model
        from ckanext.rewi_schemas.access import audit
        dataset = _create(owner, org)
        for n in range(3):
            helpers.call_action('resource_create', ctx(owner),
                                package_id=dataset['id'], name='r{}'.format(n),
                                url='https://example.org/r{}.csv'.format(n))
        pkg = model.Package.get(dataset['id'])
        before = [r.id for r in pkg.resources]
        context = {audit.PREVIOUS_KEY: {pkg.id: audit.state_of(pkg)}}
        audit.on_package_update('package_update', context=context,
                                data_dict={'id': pkg.id},
                                result={'id': pkg.id})
        assert 'resources_all' not in sa.inspect(pkg).unloaded
        assert [r.id for r in pkg.resources] == before

    def test_each_upload_is_stored_under_its_own_resource(
            self, owner, org, create_with_upload):
        import sqlalchemy as sa
        import ckan.model as model
        from ckan.lib import signals, uploader
        dataset = _create(owner, org)
        created = []

        def move_first_row(sender, **kwargs):
            # Rewrite the first resource row inside resource_create's own
            # transaction, after its package_update, and force a heap scan:
            # an unordered reload then returns that row last. On dev the
            # physical row order drifted the same way on its own.
            if created:
                model.Session.execute(sa.text(
                    'SET LOCAL enable_indexscan = off; '
                    'SET LOCAL enable_bitmapscan = off'))
                model.Session.execute(sa.text(
                    "UPDATE resource SET description = 'moved' "
                    "WHERE id = :id"), {'id': created[0][0]})

        signals.action_succeeded.connect(move_first_row,
                                         sender='package_update')
        try:
            for n in range(4):
                content = 'col\nvalue-{}\n'.format(n)
                res = create_with_upload(
                    content, 'r{}.csv'.format(n), package_id=dataset['id'],
                    name='r{}'.format(n), context=ctx(owner))
                created.append((res['id'], content))
        finally:
            signals.action_succeeded.disconnect(move_first_row,
                                                sender='package_update')
        for resource_id, content in created:
            path = uploader.ResourceUpload({}).get_path(resource_id)
            assert os.path.exists(path), resource_id
            with open(path) as stream:
                assert stream.read() == content, resource_id


# -- ckan rewi-access lift-embargoes -----------------------------------------------

class TestLiftEmbargoes(object):
    pytestmark = ckan_markers()

    def _embargoed(self, owner, org, days, **kwargs):
        from .conftest import embargo_date, set_embargo
        dataset = _create(owner, org, **kwargs)
        set_embargo(dataset['id'], embargo_date(days))
        return dataset

    def test_records_each_end_once_and_never_edits(self, owner, org):
        import ckan.model as model
        from ckanext.rewi_schemas.access import embargo_lift
        ended = self._embargoed(owner, org, -1)
        running = self._embargoed(owner, org, 40)
        modified = model.Package.get(ended['id']).metadata_modified
        result = embargo_lift.lift_embargoes()
        assert result['embargoes_ended'] == 1
        assert embargo_lift.lift_embargoes()['embargoes_ended'] == 0
        rows = _embargo_audit(ended['id'])
        assert rows == [(embargo.ENDED, {'until': _day(-1),
                                         'reason': 'Paper under review'})]
        assert _embargo_audit(running['id']) == []
        pkg = model.Package.get(ended['id'])
        assert pkg.metadata_modified == modified
        assert pkg.extras['rewi_embargo_until'] == _day(-1)

    def test_a_new_embargo_ends_with_its_own_row(self, owner, org):
        from ckanext.rewi_schemas.access import embargo_lift
        from .conftest import embargo_date, set_embargo
        dataset = self._embargoed(owner, org, -5)
        embargo_lift.lift_embargoes()
        set_embargo(dataset['id'], embargo_date(-1))
        embargo_lift.lift_embargoes()
        assert [d['until'] for _a, d in _embargo_audit(dataset['id'])] == [
            _day(-5), _day(-1)]

    def test_reminders_once_to_administrators_and_data_managers(
            self, owner, org, mails):
        from ckanext.rewi_schemas.access import embargo_lift
        admin = factories.User()
        viewer = factories.User()
        helpers.call_action('organization_member_create', id=org['id'],
                            username=admin['name'], role='admin')
        helpers.call_action('organization_member_create', id=org['id'],
                            username=viewer['name'], role='member')
        soon = self._embargoed(owner, org, 14)
        self._embargoed(owner, org, 15)
        assert embargo_lift.lift_embargoes()['reminders_sent'] == 1
        assert {m['to'] for m in mails} == {owner['name'], admin['name']}
        assert all(_day(14) in m['subject'] for m in mails)
        assert all('Paper under review' in m['body'] for m in mails)
        assert embargo_lift.lift_embargoes()['reminders_sent'] == 0
        assert len(mails) == 2
        assert [a for a, _d in _embargo_audit(soon['id'])] == [
            'dataset.embargo_reminder']

    def test_reminder_days_are_configurable(self, owner, org, mails,
                                            ckan_config, monkeypatch):
        from ckanext.rewi_schemas.access import embargo_lift
        monkeypatch.setitem(ckan_config,
                            'rewi.access.embargo_reminder_days', '30')
        self._embargoed(owner, org, 25)
        assert embargo_lift.lift_embargoes()['reminders_sent'] == 1

    def test_cli(self, cli, owner, org):
        from ckanext.rewi_schemas.access.cli import rewi_access
        self._embargoed(owner, org, -1)
        result = cli.invoke(rewi_access, ['lift-embargoes'])
        assert result.exit_code == 0, result.output
        assert 'embargoes_ended: 1' in result.output
