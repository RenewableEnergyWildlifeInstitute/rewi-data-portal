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
    hidden = world.make_project(world.alpha_editor, world.alpha,
                                rewi_access_tier='private')
    assert hidden['private'] is True
    # E1: a private project looks missing, not forbidden, to an outsider.
    with pytest.raises(tk.ObjectNotFound):
        world.call('package_show', world.outsider, id=hidden['id'])
    with pytest.raises(tk.ObjectNotFound):
        world.call('rewi_project_summary', world.outsider, id=hidden['id'])


def test_project_tier_default_with_real_tiers(world):
    """An API create without a tier gives a public, visible project; an
    update that leaves the tier out keeps a private project private."""
    created = world.call('package_create', world.alpha_editor,
                         type='project', name='api-project',
                         title='API project', owner_org=world.alpha['id'])
    assert created['rewi_access_tier'] == 'public'
    assert created['private'] is False
    hidden = world.make_project(world.alpha_editor, world.alpha,
                                rewi_access_tier='private')
    sent = {k: v for k, v in hidden.items()
            if k not in ('rewi_access_tier', 'private')}
    world.call('package_update', world.alpha_editor, **sent)
    updated = world.call('package_show', world.alpha_editor, id=hidden['id'])
    assert updated['rewi_access_tier'] == 'private'
    assert updated['private'] is True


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
                       rewi_access_tier='private')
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
