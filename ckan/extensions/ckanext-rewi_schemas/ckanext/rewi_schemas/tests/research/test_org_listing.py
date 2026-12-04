# encoding: utf-8
"""org_listing: organizations as the viewer may see them (pytest-ckan)."""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from ckanext.rewi_schemas.research import org_listing  # noqa: E402
from ckanext.rewi_schemas.research import search_params  # noqa: E402

from .conftest import ckan_markers, context_for  # noqa: E402

pytestmark = ckan_markers()


@pytest.fixture
def spy(monkeypatch):
    """Record organization_list calls; ``spy.raises`` makes it raise."""
    real = tk.get_action

    class Spy(object):
        calls = []
        raises = None

    def get_action(name):
        action = real(name)
        if name != 'organization_list':
            return action

        def wrapped(context, data_dict):
            Spy.calls.append(dict(data_dict))
            if Spy.raises is not None:
                raise Spy.raises
            return action(context, data_dict)
        return wrapped
    monkeypatch.setattr(org_listing.tk, 'get_action', get_action)
    Spy.calls = []
    return Spy


def test_rejected_parameters_give_no_organizations(world):
    assert org_listing.org_list(context_for(None), sort='nonsense desc') \
        == []


@pytest.mark.parametrize('error', [
    tk.NotAuthorized('no'), SQLAlchemyError('db down')])
def test_other_errors_are_not_hidden(world, spy, error):
    spy.raises = error
    with pytest.raises(type(error)):
        org_listing.org_list(context_for(None))


def test_org_page_never_carries_package_count(world, spy):
    orgs = org_listing.org_page(context_for(None), '', 'title asc', 25, 0)
    assert {o['name'] for o in orgs} >= {world.alpha['name'],
                                         world.beta['name']}
    assert all('package_count' not in org for org in orgs)
    call = spy.calls[-1]
    for flag, value in search_params.ORG_LIST_FLAGS.items():
        assert call[flag] is value
    assert call['all_fields'] is True


def test_org_page_sorts_and_pages(world):
    names = sorted([world.alpha, world.beta, world.gamma],
                   key=lambda o: o['title'])
    page = org_listing.org_page(context_for(None), '', 'title desc', 2, 0)
    assert [o['name'] for o in page] == [o['name'] for o in names[::-1][:2]]


def test_type_counts_are_the_viewers(world):
    world.make_dataset(world.alpha_editor, world.alpha, title='Open')
    world.make_dataset(world.alpha_editor, world.alpha, title='Closed',
                       private=True)
    world.make_paper(world.alpha_editor, world.alpha)
    name = world.alpha['name']
    anonymous = org_listing.org_type_counts(context_for(None), [name])
    member = org_listing.org_type_counts(context_for(world.alpha_editor),
                                         [name])
    assert anonymous[name] == {'datasets': 1, 'projects': 1, 'papers': 1}
    assert member[name] == {'datasets': 2, 'projects': 1, 'papers': 1}


def test_type_counts_for_no_names_runs_nothing(world):
    assert org_listing.org_type_counts(context_for(None), []) == {}
