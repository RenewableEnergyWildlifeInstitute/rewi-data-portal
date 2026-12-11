# encoding: utf-8
"""rewi_harvest_source_guard: only harvesting sets "Harvested from".

The field waives the acknowledgement, project and licence rules, so an org
editor must not be able to set it through the API. Real harvest imports are
covered end to end in test_harvesting.py (the test schema carries the
guard).
"""
import pytest

from .conftest import ckan_markers, site_user_context

pytestmark = ckan_markers()

SOURCE = 'https://data.example-survey.gov/data.json'


@pytest.fixture
def editor(org):
    from ckan.tests import factories
    from ckan.tests import helpers
    user = factories.User()
    helpers.call_action('organization_member_create', id=org['id'],
                        username=user['name'], role='editor')
    return user


def as_user(user):
    return {'user': user['name'], 'ignore_auth': False}


def harvest_context():
    from ckanext.rewi_schemas.dcat.validators import HARVEST_CONTEXT_FLAG
    return site_user_context(**{HARVEST_CONTEXT_FLAG: True})


def test_editor_cannot_claim_a_harvest_source(make_dataset, editor):
    import ckan.plugins.toolkit as tk
    with pytest.raises(tk.ValidationError) as info:
        make_dataset(context=as_user(editor), rewi_harvest_source=SOURCE,
                     rewi_package_type='unvalidated')
    assert 'rewi_harvest_source' in info.value.error_dict


def test_editor_without_the_field_is_unaffected(make_dataset, editor):
    pkg = make_dataset(context=as_user(editor))
    assert not pkg.get('rewi_harvest_source')


@pytest.mark.parametrize('context', [
    harvest_context, lambda: site_user_context(rewi_internal=True),
])
def test_trusted_writers(make_dataset, context):
    pkg = make_dataset(context=context(), rewi_harvest_source=SOURCE,
                       rewi_package_type='unvalidated')
    assert pkg['rewi_harvest_source'] == SOURCE


def test_sysadmin_may_set_it(make_dataset, sysadmin):
    pkg = make_dataset(context={'user': sysadmin['name']},
                       rewi_harvest_source=SOURCE,
                       rewi_package_type='unvalidated')
    assert pkg['rewi_harvest_source'] == SOURCE


class TestEditingAHarvestedRecord:
    @pytest.fixture
    def record(self, make_dataset):
        return make_dataset(context=harvest_context(),
                            rewi_harvest_source=SOURCE,
                            rewi_package_type='unvalidated',
                            rewi_unvalidated_ack='', license_id='cc-zero')

    def test_keeping_the_value_is_allowed(self, record, editor):
        from ckan.tests import helpers
        helpers.call_action('package_patch', context=as_user(editor),
                            id=record['id'], notes='Clarified.')
        shown = helpers.call_action('package_show', id=record['id'])
        assert shown['rewi_harvest_source'] == SOURCE
        assert shown['notes'] == 'Clarified.'

    def test_a_blank_value_is_put_back(self, record, editor):
        """The edit form has no input for the field, so a form save sends
        nothing; the provenance must survive."""
        from ckan.tests import helpers
        data = helpers.call_action('package_show', id=record['id'])
        data.pop('rewi_harvest_source')
        helpers.call_action('package_update', context=as_user(editor), **data)
        shown = helpers.call_action('package_show', id=record['id'])
        assert shown['rewi_harvest_source'] == SOURCE

    def test_an_editor_cannot_clear_it(self, record, editor):
        """The guard puts the value back. (With rewi_access and
        rewi_research loaded, their licence and project rules may refuse
        the edit first; either way the provenance stays.)"""
        import ckan.plugins.toolkit as tk
        from ckan.tests import helpers
        try:
            helpers.call_action('package_patch', context=as_user(editor),
                                id=record['id'], rewi_harvest_source='')
        except tk.ValidationError:
            pass
        shown = helpers.call_action('package_show', id=record['id'])
        assert shown['rewi_harvest_source'] == SOURCE

    def test_a_sysadmin_can_make_it_local(self, record, sysadmin,
                                          make_project):
        """Clearing the field turns the record into a local dataset, which
        then has to meet the local rules (acknowledgement, project, the
        tier's licence).
        """
        from ckan.tests import helpers
        helpers.call_action('package_patch',
                            context={'user': sysadmin['name']},
                            id=record['id'], rewi_harvest_source='',
                            rewi_unvalidated_ack=True, license_id='cc-by-sa',
                            research_project=make_project()['id'])
        shown = helpers.call_action('package_show', id=record['id'])
        assert not shown.get('rewi_harvest_source')

    def test_changing_it_is_refused(self, record, editor):
        import ckan.plugins.toolkit as tk
        from ckan.tests import helpers
        with pytest.raises(tk.ValidationError) as info:
            helpers.call_action('package_patch', context=as_user(editor),
                                id=record['id'],
                                rewi_harvest_source='https://elsewhere.org')
        assert 'rewi_harvest_source' in info.value.error_dict


def test_chained_actions_flag_only_harvest_imports():
    """A plain ignore_auth call is not a harvest import."""
    from ckanext.rewi_schemas.dcat import actions
    from ckanext.rewi_schemas.dcat.validators import HARVEST_CONTEXT_FLAG
    context = {'ignore_auth': True}
    assert actions._harvest_prepare(context, {'id': 'no-such-id'}) == \
        (None, None)
    assert HARVEST_CONTEXT_FLAG not in context
