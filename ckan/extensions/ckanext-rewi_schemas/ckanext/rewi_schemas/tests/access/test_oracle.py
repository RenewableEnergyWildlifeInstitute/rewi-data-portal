# encoding: utf-8
"""E1 / R21 regressions: a PRIVATE dataset must be indistinguishable from a
non-existent one to a non-member, and a dataset's creator account id is not
public metadata.

Before these fixes CKAN core resolved the row before the auth check, so a
non-member asking for a PRIVATE dataset by name got a 403 whose message
named the internal package id (an existence oracle that also handed out the
id), while a missing name got a 404. package_search likewise returned every
dataset's ``creator_user_id`` to anonymous callers -- the ``_user_id`` a
Flask session-cookie forgery needs for any account, sysadmins included.
"""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .conftest import ckan_markers, ctx, dataset_data  # noqa: E402

pytestmark = ckan_markers()

MISSING = 'no-such-dataset-xyz'


@pytest.fixture
def org_admin():
    return factories.User()


@pytest.fixture
def org(org_admin):
    return factories.Organization(users=[
        {'name': org_admin['name'], 'capacity': 'admin'}])


def _private(org_admin, org):
    return helpers.call_action('package_create', ctx(org_admin),
                               **dataset_data(org['id'], 'private'))


class TestPrivateIsNotFound(object):
    """A non-member (and anonymous) must get the same 404 for a PRIVATE
    dataset as for a name that does not exist, with no id in the error."""

    def _missing_error(self):
        with pytest.raises(tk.ObjectNotFound) as missing:
            helpers.call_action('package_show', ctx(None), id=MISSING)
        return str(missing.value)

    def test_package_show_by_name(self, org_admin, org):
        private = _private(org_admin, org)
        baseline = self._missing_error()
        for user in (None, factories.User()):
            with pytest.raises(tk.ObjectNotFound) as hidden:
                helpers.call_action('package_show', ctx(user),
                                    id=private['name'])
            # identical to a missing dataset, and never names the id
            assert str(hidden.value) == baseline
            assert private['id'] not in str(hidden.value)

    def test_members_and_sysadmins_still_see_it(self, org_admin, org):
        private = _private(org_admin, org)
        for user in (org_admin, factories.Sysadmin()):
            shown = helpers.call_action('package_show', ctx(user),
                                        id=private['name'])
            assert shown['id'] == private['id']

    def test_resource_show_by_id(self, org, make_dataset):
        private = make_dataset(org['id'], 'private')
        resource_id = private['resources'][0]['id']
        for user in (None, factories.User()):
            with pytest.raises(tk.ObjectNotFound) as hidden:
                helpers.call_action('resource_show', ctx(user),
                                    id=resource_id)
            assert resource_id not in str(hidden.value)

    def test_package_activity_list_by_name(self, org_admin, org):
        private = _private(org_admin, org)
        with pytest.raises(tk.ObjectNotFound):
            helpers.call_action('package_activity_list', ctx(None),
                                id=private['name'])
        with pytest.raises(tk.ObjectNotFound):
            helpers.call_action('package_activity_list',
                                ctx(factories.User()), id=private['name'])

    def test_public_dataset_is_still_visible(self, org_admin, org):
        public = helpers.call_action('package_create', ctx(org_admin),
                                     **dataset_data(org['id'], 'public'))
        shown = helpers.call_action('package_show', ctx(None),
                                    id=public['name'])
        assert shown['id'] == public['id']


class TestCreatorIdNotPublic(object):
    """``creator_user_id`` is an account identifier, not dataset metadata
    (R2); it must not reach anonymous or non-member callers."""

    def test_package_show_strips_it_for_outsiders(self, org_admin, org):
        public = helpers.call_action('package_create', ctx(org_admin),
                                     **dataset_data(org['id'], 'public'))
        for user in (None, factories.User()):
            shown = helpers.call_action('package_show', ctx(user),
                                        id=public['name'])
            assert 'creator_user_id' not in shown

    def test_members_and_sysadmins_keep_it(self, org_admin, org):
        public = helpers.call_action('package_create', ctx(org_admin),
                                     **dataset_data(org['id'], 'public'))
        for user in (org_admin, factories.Sysadmin()):
            shown = helpers.call_action('package_show', ctx(user),
                                        id=public['name'])
            assert shown.get('creator_user_id') == org_admin['id']

    def test_package_search_strips_it_for_outsiders(self, org_admin, org):
        helpers.call_action('package_create', ctx(org_admin),
                            **dataset_data(org['id'], 'public'))
        result = helpers.call_action('package_search', ctx(None), q='*:*')
        assert result['results']
        for pkg in result['results']:
            assert 'creator_user_id' not in pkg
