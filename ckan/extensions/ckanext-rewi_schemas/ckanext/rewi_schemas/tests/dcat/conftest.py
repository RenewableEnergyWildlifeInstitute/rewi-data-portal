# encoding: utf-8
"""Fixtures for the rewi_dcat tests.

Plain-Python tests here (crosswalk, derive, harvest preparation, lineage)
run anywhere PyYAML is installed. The CKAN tests (profiles, publishing,
harvesting, actions) need the CKAN test stack (``make test``); everything
CKAN-specific is imported inside the fixtures so collection never needs it.

The scheming schemas are the real ``rewi_dataset.json`` minus other
components' validators (packages' schema_fixture) plus minimal stand-ins
for the research component's project and paper types, so these tests check
this component, not the others.
"""
import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, 'fixtures')
TESTS_DIR = os.path.dirname(HERE)

#: Plugins of the CKAN tests: this component, what its schema needs and
#: ckanext-dcat / ckanext-harvest.
PLUGINS = ('rewi_dcat rewi_schemas scheming_datasets validation harvest '
           'dcat dcat_rdf_harvester dcat_json_harvester')
PROFILES = 'dcat_us_3 rewi_dcat'
BASE_URI = 'https://data.rewi.test'


def fixture_path(name):
    return os.path.join(FIXTURES, name)


def read_fixture(name):
    with open(fixture_path(name), encoding='utf-8') as fh:
        return fh.read()


def _schema_fixture():
    """packages' schema_fixture module, loaded by path (tests/ is not a
    package, so it cannot be imported by name from here)."""
    path = os.path.join(TESTS_DIR, 'packages', 'schema_fixture.py')
    spec = importlib.util.spec_from_file_location('rewi_schema_fixture', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: This component's validator on rewi_harvest_source, and where it goes.
GUARD = 'rewi_harvest_source_guard'


def dataset_schema():
    """packages' test copy of rewi_dataset.json, with
    rewi_harvest_source_guard first on rewi_harvest_source (added here when
    the real schema does not carry it yet, so the guard is always tested)."""
    schema = _schema_fixture().build_schema()
    for field in schema['dataset_fields']:
        if field['field_name'] == 'rewi_harvest_source':
            names = (field.get('validators') or
                     'ignore_missing unicode_safe').split()
            if GUARD not in names:
                names.insert(0, GUARD)
            field['validators'] = ' '.join(names)
    return schema


def scheming_config():
    fixture = _schema_fixture()
    _ignored, presets = fixture.scheming_config()
    schema_path = fixture._write(dataset_schema(), 'rewi_dataset_dcat.json')
    schemas = ' '.join('ckanext.rewi_schemas:' + path for path in (
        schema_path, fixture_path('project_schema.json'),
        fixture_path('paper_schema.json')))
    return schemas, presets


def ckan_markers(db=True):
    """Markers for a CKAN test module of this folder."""
    schemas, presets = scheming_config()
    markers = [
        pytest.mark.ckan_config('ckan.plugins', PLUGINS),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        pytest.mark.ckan_config('ckanext.dcat.rdf.profiles', PROFILES),
        pytest.mark.ckan_config('ckanext.dcat.base_uri', BASE_URI),
        pytest.mark.ckan_config('ckanext.dcat.enable_content_negotiation',
                                'true'),
        pytest.mark.ckan_config('ckan.site_url', BASE_URI),
    ]
    fixtures = ['with_plugins']
    if db:
        fixtures += ['dcat_db', 'clean_index', 'no_validation_jobs']
    markers.append(pytest.mark.usefixtures(*fixtures))
    return markers


@pytest.fixture
def dcat_db(clean_db, migrate_db_for):
    """A clean database with the harvest, rewi_schemas and validation
    tables, and the built-in package types loaded."""
    migrate_db_for('harvest')
    migrate_db_for('rewi_schemas')
    from ckanext.validation.model import create_tables
    create_tables()
    from ckanext.rewi_schemas import registry
    registry.load_registry(extra_paths=[], include_plugins=False)


def site_user_context(**flags):
    """The context harvest imports and the REWI pipeline run with: the
    site user plus their flags (``rewi_harvest_import``, ``rewi_internal``).
    """
    import ckan.plugins.toolkit as tk
    site_user = tk.get_action('get_site_user')({'ignore_auth': True}, {})
    context = {'user': site_user['name'], 'ignore_auth': True}
    context.update(flags)
    return context


@pytest.fixture
def no_validation_jobs(monkeypatch):
    """Package validation is not what these tests are about: record the
    enqueues instead of touching Redis."""
    from ckanext.rewi_schemas.packages import jobs
    calls = []

    def fake(package_id, fingerprint, attempt=0):
        calls.append(package_id)
        return jobs.job_id_for(package_id)

    monkeypatch.setattr(jobs, 'enqueue_validation', fake)
    return calls


@pytest.fixture
def sysadmin():
    from ckan.tests import factories
    return factories.Sysadmin()


@pytest.fixture
def org():
    from ckan.tests import factories
    return factories.Organization()


@pytest.fixture
def make_dataset(org):
    """package_create of a REWI dataset (default: public Camtrap).
    ``context`` is passed to the action (default: helpers' ignore_auth)."""
    from ckan.tests import helpers

    def factory(context=None, **kwargs):
        tier = kwargs.pop('tier', 'public')
        data = {
            'name': 'ds-{}'.format(os.urandom(4).hex()),
            'title': 'Camera traps at a solar facility',
            'notes': 'Deployments inside and outside the fence.',
            'owner_org': org['id'],
            'rewi_package_type': 'camtrap_dp_1_0_2',
            'rewi_access_tier': tier,
            # rewi_tier_to_private (component access) is not loaded here.
            'private': tier == 'private',
            'rewi_location_precision': 'county',
            'license_id': {'public': 'cc-by-sa',
                           'private': 'rewi-hidden'}.get(
                tier, 'rewi-restricted-grant'),
        }
        data.update(kwargs)
        if data['rewi_package_type'] == 'unvalidated':
            data.setdefault('rewi_unvalidated_ack', 'true')
        return helpers.call_action('package_create', context=context, **data)

    return factory


@pytest.fixture
def make_project(org):
    from ckan.tests import helpers

    def factory(**kwargs):
        data = {
            'type': 'project',
            'name': 'proj-{}'.format(os.urandom(4).hex()),
            'title': 'Solar wildlife study',
            'owner_org': org['id'],
            'rewi_access_tier': 'public',
        }
        data.update(kwargs)
        return helpers.call_action('package_create', **data)

    return factory


@pytest.fixture
def make_paper(org):
    from ckan.tests import helpers

    def factory(**kwargs):
        data = {
            'type': 'paper',
            'name': 'paper-{}'.format(os.urandom(4).hex()),
            'title': 'Wildlife use of solar facilities',
            'owner_org': org['id'],
            'rewi_access_tier': 'public',
            'doi': '10.1002/jwmg.22001',
            'license_id': 'cc-by',
        }
        data.update(kwargs)
        return helpers.call_action('package_create', **data)

    return factory


@pytest.fixture
def serialize():
    """CKAN dataset dict -> rdflib Graph through ``dcat_us_3 rewi_dcat``."""
    from rdflib import Graph
    from ckanext.dcat.processors import RDFSerializer

    def run(dataset_dict):
        serializer = RDFSerializer(profiles=PROFILES.split())
        text = serializer.serialize_dataset(dataset_dict, _format='turtle')
        graph = Graph()
        graph.parse(data=text, format='turtle')
        return graph, text

    return run


@pytest.fixture
def parse():
    """Turtle text -> CKAN dataset dicts through ``dcat_us_3 rewi_dcat``."""
    from ckanext.dcat.processors import RDFParser

    def run(text, dataset_type='dataset'):
        parser = RDFParser(profiles=PROFILES.split(),
                           dataset_type=dataset_type)
        parser.parse(text, _format='turtle')
        return list(parser.datasets())

    return run
