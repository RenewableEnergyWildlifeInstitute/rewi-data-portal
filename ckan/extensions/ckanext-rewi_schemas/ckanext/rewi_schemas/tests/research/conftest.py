# encoding: utf-8
"""Fixtures for the CKAN-backed research tests.

CKAN is imported inside the fixtures, so the plain-Python tests in this
folder still run where CKAN is not installed.

The world most tests use: organization ``alpha`` (leads ``project``),
``beta`` (a partner of the project), ``gamma`` (unrelated), a user in each,
a user named on the project, a sysadmin and a user in no organization.
"""
import os

import pytest

from . import schema_fixture

#: This component plus what its schemas need. Other REWI plugins are left
#: out on purpose (see schema_fixture).
PLUGINS = 'rewi_schemas rewi_research scheming_datasets validation'


def ckan_markers(plugins=PLUGINS):
    """Markers every CKAN test module in this folder applies."""
    schemas, presets = schema_fixture.scheming_config()
    return [
        pytest.mark.ckan_config('ckan.plugins', plugins),
        pytest.mark.ckan_config('scheming.dataset_schemas', schemas),
        pytest.mark.ckan_config('scheming.presets', presets),
        pytest.mark.ckan_config('ckanext.validation.run_on_create_async',
                                'true'),
        pytest.mark.ckan_config('ckanext.validation.run_on_update_async',
                                'true'),
        pytest.mark.usefixtures('with_plugins', 'research_db',
                                'no_package_jobs'),
    ]


@pytest.fixture
def research_db(clean_db, clean_index, migrate_db_for):
    """A clean database and search index with the tables rewi_schemas'
    hooks read (its package-validation table and the validation fork's)."""
    migrate_db_for('rewi_schemas')
    from ckanext.validation.model import create_tables
    create_tables()
    from ckanext.rewi_schemas import registry
    registry.load_registry(extra_paths=[], include_plugins=False)


@pytest.fixture
def no_package_jobs(monkeypatch):
    """Package validation is component packages' business: never enqueue."""
    from ckanext.rewi_schemas.packages import jobs
    monkeypatch.setattr(jobs, 'enqueue_validation',
                        lambda *args, **kwargs: None)


def context_for(user):
    """An action context acting as ``user`` (a user dict, or None for an
    anonymous caller), with auth checks on."""
    return {'user': user['name'] if user else '', 'ignore_auth': False}


def unique(prefix):
    return '{}-{}'.format(prefix, os.urandom(4).hex())


class World(object):
    """Organizations, users and a project, with factories for records."""

    def __init__(self):
        from ckan.tests import factories
        self.factories = factories
        self.sysadmin = factories.Sysadmin()
        self.alpha_editor = factories.User()
        self.beta_editor = factories.User()
        self.gamma_editor = factories.User()
        self.listed = factories.User()
        self.outsider = factories.User()
        self.alpha = factories.Organization(users=[
            {'name': self.alpha_editor['name'], 'capacity': 'editor'}])
        self.beta = factories.Organization(users=[
            {'name': self.beta_editor['name'], 'capacity': 'editor'}])
        self.gamma = factories.Organization(users=[
            {'name': self.gamma_editor['name'], 'capacity': 'editor'},
            {'name': self.listed['name'], 'capacity': 'editor'}])
        self.project = self.make_project(
            self.alpha_editor, self.alpha,
            title='Pronghorn and solar project',
            partner_orgs=[self.beta['name']],
            project_members=[{'user': self.listed['name'], 'role': 'Co-I'}])

    def call(self, action, user, **data):
        from ckan.tests import helpers
        return helpers.call_action(action, context_for(user), **data)

    def make_project(self, user, org, **kwargs):
        data = {'name': unique('project'), 'title': 'A project',
                'owner_org': org['id'], 'rewi_access_tier': 'public'}
        data.update(kwargs)
        return self.call('package_create', user, type='project', **data)

    def make_dataset(self, user, org, legacy_link=False, **kwargs):
        """A dataset of ``org``, linked to the world's project unless it is
        Private (Private datasets cannot join projects). ``legacy_link``
        saves as the pipeline does (``rewi_internal``), which the link
        rules let through: how a Private dataset linked before the rule
        looks."""
        data = {'name': unique('dataset'), 'title': 'A dataset',
                'owner_org': org['id'], 'rewi_package_type': 'unvalidated',
                'rewi_unvalidated_ack': 'true', 'rewi_access_tier': 'public',
                'rewi_location_precision': 'county'}
        if kwargs.get('rewi_access_tier') != 'private' or legacy_link:
            data['research_project'] = self.project['id']
        data.update(kwargs)
        if legacy_link:
            from ckan.tests import helpers
            context = dict(context_for(user), rewi_internal=True)
            return helpers.call_action('package_create', context, **data)
        return self.call('package_create', user, **data)

    def make_legacy_private_project(self, user, org, **kwargs):
        """A project saved as Private before projects could no longer be
        (client decision 2026-12-14): created Public, then changed in the
        database and reindexed."""
        import ckan.model as model
        from ckan.lib import search
        project = self.make_project(user, org, **kwargs)
        pkg = model.Package.get(project['id'])
        pkg.extras['rewi_access_tier'] = 'private'
        pkg.private = True
        model.Session.commit()
        search.rebuild(pkg.id)
        return dict(project, rewi_access_tier='private', private=True)

    def make_paper(self, user, org, legacy_link=False, **kwargs):
        """A paper of ``org``. ``legacy_link`` saves as the pipeline does,
        so it may list a Private dataset, as papers saved before the rule
        could."""
        data = {'name': unique('paper'), 'title': 'A paper',
                'owner_org': org['id']}
        data.update(kwargs)
        if legacy_link:
            from ckan.tests import helpers
            context = dict(context_for(user), rewi_internal=True)
            return helpers.call_action('package_create', context,
                                       type='paper', **data)
        return self.call('package_create', user, type='paper', **data)


@pytest.fixture
def world():
    return World()


@pytest.fixture
def token():
    from ckan.tests import factories

    def make(user):
        return {'Authorization': factories.APIToken(
            user=user['name'])['token']}
    return make
