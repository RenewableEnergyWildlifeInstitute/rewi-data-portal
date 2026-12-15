# encoding: utf-8
"""Private datasets stay out of research projects and papers; projects are
never Private (client decision 2026-12-14, architecture.md 7.2).

These run with this component only (the schema copies without access's
validators), so a Private dataset sets ``private`` itself."""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import helpers  # noqa: E402

from .conftest import ckan_markers  # noqa: E402

pytestmark = ckan_markers()

PRIVATE = {'rewi_access_tier': 'private', 'private': True}


def _errors(excinfo):
    return excinfo.value.error_dict


class TestDatasetProjectLink(object):

    def test_private_dataset_cannot_join_a_project(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_dataset(world.alpha_editor, world.alpha,
                               research_project=world.project['id'],
                               **PRIVATE)
        assert _errors(excinfo)['research_project'] == [
            'Private datasets cannot join a research project. Choose Public '
            'or Restricted Access, or leave the research project empty.']

    def test_private_dataset_needs_no_project(self, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     research_project='', **PRIVATE)
        assert not dataset.get('research_project')

    def test_making_a_linked_dataset_private_is_refused(self, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        with pytest.raises(tk.ValidationError) as excinfo:
            world.call('package_patch', world.alpha_editor, id=dataset['id'],
                       **PRIVATE)
        message = _errors(excinfo)['research_project'][0]
        assert 'remove the research project first' in message
        # Unlinking in the same save is the way out.
        world.call('package_patch', world.alpha_editor, id=dataset['id'],
                   research_project='', **PRIVATE)
        shown = world.call('package_show', world.alpha_editor,
                           id=dataset['id'])
        assert shown['rewi_access_tier'] == 'private'
        assert not shown.get('research_project')

    def test_an_update_without_the_tier_keeps_the_rule(self, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     research_project='', **PRIVATE)
        with pytest.raises(tk.ValidationError) as excinfo:
            world.call('package_patch', world.alpha_editor, id=dataset['id'],
                       research_project=world.project['id'])
        assert 'research_project' in _errors(excinfo)

    def test_pipeline_writes_are_exempt(self, world):
        """rewi_internal saves (the pipeline, the upgrade CLI) are not
        refused, so a dataset linked before the rule can still be
        validated and promoted."""
        context = {'user': world.sysadmin['name'], 'ignore_auth': True,
                   'rewi_internal': True}
        dataset = helpers.call_action(
            'package_create', context, name='legacy-private',
            owner_org=world.alpha['id'], rewi_package_type='unvalidated',
            rewi_unvalidated_ack='true', rewi_location_precision='county',
            research_project=world.project['id'], **PRIVATE)
        assert dataset['research_project'] == world.project['id']


class TestPaperDatasets(object):

    def test_paper_cannot_list_a_private_dataset(self, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     name='private-counts',
                                     research_project='', **PRIVATE)
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.alpha_editor, world.alpha,
                             related_datasets=[dataset['name']])
        assert _errors(excinfo)['related_datasets'] == [
            'private-counts is Private, and Private datasets cannot be '
            'listed on a paper. Remove it, or ask its owner to choose Public '
            'or Restricted Access.']

    def test_restricted_access_datasets_may_be_listed(self, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha,
                                     rewi_access_tier='meta_only')
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 related_datasets=[dataset['id']])
        assert paper['related_datasets'] == [dataset['id']]

    def test_listed_dataset_cannot_become_private(self, world):
        dataset = world.make_dataset(world.alpha_editor, world.alpha)
        world.make_paper(world.alpha_editor, world.alpha,
                         title='Pronghorn paper',
                         related_datasets=[dataset['id']])
        with pytest.raises(tk.ValidationError) as excinfo:
            world.call('package_patch', world.alpha_editor, id=dataset['id'],
                       research_project='', **PRIVATE)
        errors = _errors(excinfo)
        assert 'research_project' not in errors
        assert errors['rewi_access_tier'] == [
            'This dataset is listed on 1 paper(s) (Pronghorn paper), and '
            'Private datasets cannot be listed on papers. Ask the papers\' '
            'editors to remove it first, or choose Public or Restricted '
            'Access.']


class TestProjectTier(object):

    def test_projects_cannot_be_private(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_project(world.alpha_editor, world.alpha,
                               rewi_access_tier='private')
        assert _errors(excinfo)['rewi_access_tier'] == [
            'Projects cannot be Private: a project page is visible to '
            'everyone. Choose Public or Restricted Access.']

    def test_a_stored_private_project_must_choose_another_tier(self, world):
        """A project still Private from before the upgrade: a save that
        leaves the tier out is refused with the same message, not
        silently made Public."""
        project = world.make_project(world.alpha_editor, world.alpha)
        pkg = model.Package.get(project['id'])
        pkg.extras['rewi_access_tier'] = 'private'
        model.Session.commit()
        with pytest.raises(tk.ValidationError) as excinfo:
            world.call('package_patch', world.alpha_editor, id=project['id'],
                       title='Renamed')
        assert 'Projects cannot be Private' in \
            _errors(excinfo)['rewi_access_tier'][0]
        world.call('package_patch', world.alpha_editor, id=project['id'],
                   rewi_access_tier='meta_only')
        assert model.Package.get(project['id']).extras[
            'rewi_access_tier'] == 'meta_only'

    def test_hidden_organization_cannot_lead(self, world):
        org = model.Group.get(world.gamma['id'])
        org.extras['rewi_hidden'] = 'true'
        model.Session.commit()
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_project(world.gamma_editor, world.gamma)
        errors = _errors(excinfo)
        assert errors['owner_org'][0].startswith(
            'A hidden organization cannot lead a research project')
        assert 'rewi_access_tier' not in errors
        # Its people can still be listed on another organization's project.
        project = world.make_project(
            world.alpha_editor, world.alpha,
            project_members=[{'user': world.gamma_editor['name'],
                              'role': 'Co-I'}])
        assert project['project_members'][0]['user'] == \
            world.gamma_editor['name']
