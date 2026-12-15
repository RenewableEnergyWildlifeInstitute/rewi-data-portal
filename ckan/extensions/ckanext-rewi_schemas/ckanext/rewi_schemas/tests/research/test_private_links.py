# encoding: utf-8
"""Projects are never Private, and hidden organizations cannot lead them
(client decision 2026-12-14, architecture.md 7.2).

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
