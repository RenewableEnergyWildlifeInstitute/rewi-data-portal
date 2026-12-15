# encoding: utf-8
"""rewi_research with rewi_access and the unmodified schemas (pytest-ckan).

The other tests in this folder strip access's validators from the schemas
so this component can be tested on its own. These run the real
``rewi_dataset.json``, ``rewi_project.json`` and ``rewi_paper.json`` with
both plugins, which is how the portal runs: tiers set ``private``, the
paper tier is forced public before ``rewi_tier_to_private`` runs, and
access's search whitelist (E5) still lets unified search facet.
"""
import pytest

pytest.importorskip('ckan.tests.factories')
pytest.importorskip('ckanext.rewi_schemas.access.plugin')

import ckan.plugins.toolkit as tk  # noqa: E402

REAL_SCHEMAS = ' '.join(
    'ckanext.rewi_schemas:schemas/{}'.format(name) for name in
    ('rewi_dataset.json', 'rewi_project.json', 'rewi_paper.json'))
REAL_PRESETS = ('ckanext.scheming:presets.json '
                'ckanext.validation:presets.json '
                'ckanext.rewi_schemas:schemas/rewi_presets.json')

pytestmark = [
    pytest.mark.ckan_config(
        'ckan.plugins', 'rewi_access rewi_research rewi_schemas '
        'scheming_datasets validation activity'),
    pytest.mark.ckan_config('scheming.dataset_schemas', REAL_SCHEMAS),
    pytest.mark.ckan_config('scheming.presets', REAL_PRESETS),
    pytest.mark.ckan_config('ckanext.validation.run_on_create_async', 'true'),
    pytest.mark.ckan_config('ckanext.validation.run_on_update_async', 'true'),
    pytest.mark.usefixtures('with_plugins', 'access_research_db',
                            'no_package_jobs'),
]


@pytest.fixture
def access_research_db(clean_db, clean_index, migrate_db_for):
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


def test_paper_is_public_whatever_is_sent(world):
    paper = world.make_paper(world.alpha_editor, world.alpha,
                             rewi_access_tier='private', private=True,
                             license_id='cc-nc')
    assert paper['rewi_access_tier'] == 'public'
    assert paper['private'] is False
    # The article keeps its own licence: R21's CC BY rule is for data.
    assert paper['license_id'] == 'cc-nc'


def test_project_tier_drives_visibility(world):
    assert world.project['rewi_access_tier'] == 'public'
    assert world.project['private'] is False
    restricted = world.make_project(world.alpha_editor, world.alpha,
                                    rewi_access_tier='meta_only')
    assert restricted['private'] is False
    with pytest.raises(tk.ValidationError) as excinfo:
        world.make_project(world.alpha_editor, world.alpha,
                           rewi_access_tier='private')
    assert 'Projects cannot be Private' in \
        excinfo.value.error_dict['rewi_access_tier'][0]
    # E1: a Private project left from before the upgrade still looks
    # missing, not forbidden, to an outsider.
    hidden = world.make_legacy_private_project(world.alpha_editor,
                                               world.alpha)
    with pytest.raises(tk.ObjectNotFound):
        world.call('package_show', world.outsider, id=hidden['id'])
    with pytest.raises(tk.ObjectNotFound):
        world.call('rewi_project_summary', world.outsider, id=hidden['id'])


def test_project_tier_default_with_real_tiers(world):
    """An API create without a tier gives a public, visible project; an
    update that leaves the tier out keeps a Restricted Access project
    Restricted Access."""
    created = world.call('package_create', world.alpha_editor,
                         type='project', name='api-project',
                         title='API project', owner_org=world.alpha['id'])
    assert created['rewi_access_tier'] == 'public'
    assert created['private'] is False
    restricted = world.make_project(world.alpha_editor, world.alpha,
                                    rewi_access_tier='meta_only')
    sent = {k: v for k, v in restricted.items()
            if k not in ('rewi_access_tier', 'private')}
    world.call('package_update', world.alpha_editor, **sent)
    updated = world.call('package_show', world.alpha_editor,
                         id=restricted['id'])
    assert updated['rewi_access_tier'] == 'meta_only'
    assert updated['private'] is False


def test_hidden_organization_cannot_lead_a_project(world):
    """With the real schemas the lead check speaks first, instead of the
    generic "everything it owns must be Private"."""
    import ckan.model as model
    org = model.Group.get(world.gamma['id'])
    org.extras['rewi_hidden'] = 'true'
    model.Session.commit()
    for tier in ('public', 'meta_only'):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_project(world.gamma_editor, world.gamma,
                               rewi_access_tier=tier)
        errors = excinfo.value.error_dict
        assert list(errors) == ['owner_org']
        assert 'hidden organization cannot lead' in errors['owner_org'][0]


def test_real_dataset_schema_requires_and_checks_the_project(world):
    with pytest.raises(tk.ValidationError) as excinfo:
        world.make_dataset(world.alpha_editor, world.alpha,
                           research_project='')
    assert 'research_project' in excinfo.value.error_dict
    with pytest.raises(tk.ValidationError) as excinfo:
        world.make_dataset(world.gamma_editor, world.gamma)
    assert excinfo.value.error_dict['research_project'] == [
        'You cannot link datasets to this project']


def test_restricted_count_with_real_tiers(world):
    world.make_dataset(world.beta_editor, world.beta,
                       title='Beta private telemetry',
                       rewi_access_tier='private', legacy_link=True)
    summary = world.call('rewi_project_summary', None,
                         id=world.project['id'])
    assert summary['datasets'] == 0
    assert summary['restricted_datasets'] == 1


def test_unified_search_facets_survive_the_whitelist(world):
    world.make_dataset(world.alpha_editor, world.alpha,
                       title='Pronghorn counts', rewi_access_tier='public')
    world.make_paper(world.alpha_editor, world.alpha, title='Pronghorn paper',
                     year='2021', research_projects=[world.project['id']])
    result = world.call('rewi_search', None, q='pronghorn')
    assert result['count'] == 3
    facets = result['search_facets']
    assert {'dataset_type', 'research_project', 'year',
            'rewi_access_tier'} <= set(facets)
    years = {item['name'] for item in facets['year']['items']}
    assert '2021' in years


def test_pages_render_with_access_templates(app, world):
    paper = world.make_paper(world.alpha_editor, world.alpha,
                             title='Pronghorn paper',
                             research_projects=[world.project['id']])
    assert app.get('/project/{}'.format(world.project['name'])
                   ).status_code == 200
    assert app.get('/paper/{}'.format(paper['name'])).status_code == 200
    resp = app.get('/search', query_string={'q': 'pronghorn'})
    assert paper['title'] in resp.body


# -- Browse: organizations as the viewer may see them ------------------------

def _org_tab_count(body):
    import re
    match = re.search(r'data-tab="organizations"[^>]*>Organizations'
                      r'<span class="rewi-count">\((\d+)\)', body)
    return int(match.group(1))


def _org_surfaces(body):
    """The parts of a Browse page that name organizations: the cards, the
    "holding matching records" block, the All tab's strip and the sidebar's
    Organizations filter. (A record's own card names its owner; in the
    forced state below that record is public, so it may be listed.)"""
    import re
    parts = []
    for pattern in (r'data-testid="org-cards".*?</ul>',
                    r'data-testid="org-holders".*?</section>',
                    r'data-testid="org-strip".*?</p>',
                    r'<aside class="secondary.*?</aside>'):
        parts.extend(re.findall(pattern, body, re.S))
    return parts


@pytest.fixture
def hidden_org(world):
    """Organization 'Secret Lab', hidden, owning one private dataset that
    is then made public behind the action layer's back: the inconsistent
    state the second check exists for."""
    import ckan.model as model
    from ckan.lib import search
    from ckan.tests import factories, helpers
    member = factories.User()
    org = factories.Organization(title='Secret Lab', users=[
        {'name': member['name'], 'capacity': 'editor'}])
    dataset = world.make_dataset(member, org, title='Secret bats',
                                 tags=[{'name': 'bats'}],
                                 rewi_access_tier='private')
    helpers.call_action('organization_patch',
                        {'user': world.sysadmin['name']},
                        id=org['id'], rewi_hidden='true')
    # check_can_hide and rewi_tier_to_private keep a hidden organization's
    # records private; go around them on purpose.
    model.Session.query(model.Package).filter_by(id=dataset['id']).update(
        {'private': False})
    model.Session.commit()
    search.rebuild(dataset['id'])
    return {'org': org, 'member': member, 'dataset': dataset}


def test_hidden_org_never_surfaces_on_browse(app, world, hidden_org, token):
    org = hidden_org['org']
    # Precondition: the record facet does name the hidden organization,
    # so the pages below must be filtering it out themselves.
    raw = tk.get_action('package_search')(
        {'user': ''}, {'q': 'Secret bats', 'rows': 0,
                       'facet.field': ['organization']})
    assert org['name'] in {i['name'] for i in
                           raw['search_facets']['organization']['items']}

    for headers in ({}, token(world.outsider)):
        visible = tk.get_action('organization_list')(
            {'user': world.outsider['name'] if headers else ''}, {})
        assert org['name'] not in visible
        for query in ({}, {'tab': 'organizations'}, {'q': 'Secret'},
                      {'tab': 'organizations', 'q': 'Secret'},
                      {'tab': 'organizations', 'tags': 'bats'},
                      {'tags': 'bats'}):
            body = app.get('/search', query_string=query,
                           headers=headers).body
            # No link anywhere filters by it (facet, holders, cards).
            assert 'organization=' + org['name'] not in body, query
            for part in _org_surfaces(body):
                assert 'Secret Lab' not in part, query
                assert org['name'] not in part, query
        body = app.get('/search', query_string={'tab': 'organizations'},
                       headers=headers).body
        assert _org_tab_count(body) == len(visible)

    body = app.get('/search', query_string={'tab': 'organizations'},
                   headers=token(world.sysadmin)).body
    assert 'Secret Lab' in body


def test_card_counts_follow_the_viewer(app, world, token):
    world.make_dataset(world.alpha_editor, world.alpha, title='Open',
                       rewi_access_tier='public')
    world.make_dataset(world.alpha_editor, world.alpha, title='Closed',
                       rewi_access_tier='private')
    query = {'tab': 'organizations', 'q': world.alpha['title']}

    def counts(headers):
        body = app.get('/search', query_string=query, headers=headers).body
        start = body.index('data-org="{}"'.format(world.alpha['name']))
        card = body[start:body.index('</li>', start)]
        return card[card.index('data-testid="org-card-counts"'):]

    assert '1 dataset' in counts({})
    assert '2 datasets' in counts(token(world.alpha_editor))
