# encoding: utf-8
"""The project and paper schemas against architecture.md 7.2 (plain Python).
"""
import json
import os

import pytest

from . import schema_fixture

SCHEMAS = os.path.join(schema_fixture.EXT_DIR, 'schemas')
INI = os.path.join(schema_fixture.EXT_DIR, '..', '..', '..', '..', 'config',
                   'ckan.ini.d', '30-research.ini')
TEMPLATES = os.path.join(schema_fixture.EXT_DIR, 'research', 'templates')


def _load(name):
    with open(os.path.join(SCHEMAS, name), encoding='utf-8') as fh:
        return json.load(fh)


def _fields(schema):
    return {f['field_name']: f for f in schema['dataset_fields']}


@pytest.fixture(scope='module')
def project():
    return _load('rewi_project.json')


@pytest.fixture(scope='module')
def paper():
    return _load('rewi_paper.json')


def test_dataset_types(project, paper):
    assert project['dataset_type'] == 'project'
    assert paper['dataset_type'] == 'paper'


def test_project_fields_are_those_of_section_7_2(project):
    assert set(_fields(project)) == {
        'title', 'name', 'notes', 'project_status', 'start_date',
        'end_date', 'principal_investigator', 'funding_organizations',
        'project_url', 'image_url', 'owner_org', 'partner_orgs',
        'project_members', 'rewi_facilities', 'spatial', 'taxa_focus',
        'methods', 'tag_string', 'rewi_access_tier', 'key_questions',
        'rewi_location_precision', 'rewi_spatial_exact', 'rewi_spatial_source',
        'rewi_spatial_places'}


def test_every_retired_group_field_is_ported(project):
    """research_project_group.json's fields move to the project schema
    (architecture.md 7.5); the group file may already be deleted. The
    free-text funding_source has since become the funding_organizations
    list (client review, 2026-11)."""
    retired = ['title', 'name', 'notes', 'project_status', 'start_date',
               'end_date', 'principal_investigator', 'funding_source',
               'project_url', 'image_url']
    path = os.path.join(SCHEMAS, 'research_project_group.json')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as fh:
            retired = [f['field_name'] for f in json.load(fh)['fields']]
    renamed = {'funding_source': 'funding_organizations'}
    retired = [renamed.get(name, name) for name in retired]
    fields = _fields(project)
    assert set(retired) <= set(fields)
    choices = [c['value'] for c in fields['project_status']['choices']]
    assert choices == ['planned', 'active', 'complete']


def test_project_people_and_partners(project):
    fields = _fields(project)
    members = {f['field_name']: f
               for f in fields['project_members']['repeating_subfields']}
    assert set(members) == {'user', 'role'}
    assert 'rewi_user_exists' in members['user']['validators'].split()
    assert [c['value'] for c in members['role']['choices']] == [
        'PI', 'Co-I', 'Data Manager', 'Field Lead', 'Contributor']
    assert 'rewi_partner_orgs' in fields['partner_orgs']['validators']
    assert project['after_validators'] == 'rewi_drop_blank_records'


def test_project_tier_defaults_to_public(project):
    tier = _fields(project)['rewi_access_tier']
    assert tier['preset'] == 'rewi_tier'
    assert tier['default'] == 'public'
    validators = tier['validators'].split()
    # The API default runs before the required check, and the tier is
    # settled before rewi_tier_to_private derives ``private`` from it.
    assert validators.index('rewi_project_tier_default') < \
        validators.index('scheming_required') < \
        validators.index('rewi_tier_to_private')
    # Projects are never Private, and hidden organizations cannot lead
    # them (client decision 2026-12-14, architecture.md 7.2).
    assert [c['value'] for c in tier['choices']] == ['public', 'meta_only']
    assert validators.index('rewi_project_lead_visible') < \
        validators.index('rewi_tier_to_private')


def test_facility_codes_offer_suggestions(project, paper):
    for schema in (project, paper):
        field = _fields(schema)['rewi_facilities']
        assert field['preset'] == 'rewi_facility_codes'
        assert field['form_snippet'] == 'rewi_facility_codes.html'


def test_paper_fields_are_those_of_section_7_2(paper):
    assert set(_fields(paper)) == {
        'doi', 'title', 'name', 'authors', 'journal', 'year', 'volume',
        'pages', 'notes', 'citation', 'url', 'open_access', 'license_id',
        'research_projects', 'related_datasets', 'rewi_facilities',
        'rewi_taxa', 'owner_org', 'rewi_access_tier'}
    authors = [f['field_name'] for f in
               _fields(paper)['authors']['repeating_subfields']]
    assert authors == ['name', 'orcid', 'affiliation']


def test_paper_validators(paper):
    fields = _fields(paper)
    assert fields['rewi_access_tier']['validators'].split()[:2] == [
        'rewi_force_public', 'rewi_tier_to_private']
    assert fields['rewi_access_tier']['form_snippet'] is None
    assert 'rewi_doi_normalize_unique' in fields['doi']['validators']
    assert fields['doi']['form_snippet'] == 'rewi_doi.html'
    assert 'rewi_can_link_projects' in \
        fields['research_projects']['validators']
    assert 'rewi_dataset_refs' in fields['related_datasets']['validators']
    assert 'rewi_paper_resources_open_access' in \
        fields['open_access']['validators']
    assert fields['citation']['validators'] == 'rewi_paper_citation'


def test_snippets_named_in_schemas_exist(project, paper):
    for schema in (project, paper):
        for field in schema['dataset_fields']:
            for kind in ('form_snippet', 'display_snippet'):
                name = field.get(kind)
                if not name or not name.startswith('rewi_') or \
                        name in ('rewi_organization.html',
                                 'rewi_checkbox.html', 'rewi_bool.html',
                                 'rewi_study_area.html'):
                    continue
                folder = 'form_snippets' if kind == 'form_snippet' \
                    else 'display_snippets'
                assert os.path.exists(os.path.join(
                    TEMPLATES, 'scheming', folder, name)), name


def test_ini_lists_all_three_schemas():
    if not os.path.exists(INI):
        pytest.skip('ckan/config is not part of an installed extension')
    with open(INI, encoding='utf-8') as fh:
        lines = [line for line in fh if line.startswith(
            'scheming.dataset_schemas')]
    assert lines == [
        'scheming.dataset_schemas = '
        'ckanext.rewi_schemas:schemas/rewi_dataset.json '
        'ckanext.rewi_schemas:schemas/rewi_project.json '
        'ckanext.rewi_schemas:schemas/rewi_paper.json\n']


def test_test_copies_only_drop_foreign_validators():
    for name in ('rewi_project.json', 'rewi_paper.json',
                 'rewi_dataset.json'):
        built = schema_fixture.build_schema(name)
        text = json.dumps(built)
        for foreign in schema_fixture.FOREIGN_VALIDATORS:
            assert foreign not in text
        assert len(built['dataset_fields']) == len(
            _load(name)['dataset_fields'])
