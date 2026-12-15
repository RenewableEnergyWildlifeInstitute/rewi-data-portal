# encoding: utf-8
"""Project links, people, DOIs and paper rules against a real CKAN
(pytest-ckan). Run inside the ckan-dev image:
``pytest --ckan-ini=test.ini ckanext/rewi_schemas/tests/research``.
"""
import json

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402

from .conftest import ckan_markers, context_for, unique  # noqa: E402

pytestmark = ckan_markers()

DENIED = 'You cannot link datasets to this project'


def _errors(excinfo):
    return excinfo.value.error_dict


# -- rewi_can_link_project ----------------------------------------------------

class TestLinkRule(object):

    def test_lead_org_member_may_link(self, world):
        ds = world.make_dataset(world.alpha_editor, world.alpha)
        assert ds['research_project'] == world.project['id']

    def test_partner_org_member_may_link(self, world):
        ds = world.make_dataset(world.beta_editor, world.beta)
        assert ds['research_project'] == world.project['id']

    def test_listed_member_may_link_from_another_org(self, world):
        ds = world.make_dataset(world.listed, world.gamma)
        assert ds['research_project'] == world.project['id']

    def test_sysadmin_may_link(self, world):
        ds = world.make_dataset(world.sysadmin, world.gamma)
        assert ds['research_project'] == world.project['id']

    def test_unrelated_org_member_is_denied(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_dataset(world.gamma_editor, world.gamma)
        assert DENIED in _errors(excinfo)['research_project']

    def test_project_can_be_named_by_name_and_is_stored_as_id(self, world):
        ds = world.make_dataset(world.alpha_editor, world.alpha,
                                research_project=world.project['name'])
        assert ds['research_project'] == world.project['id']

    def test_unknown_project(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_dataset(world.alpha_editor, world.alpha,
                               research_project='no-such-project')
        assert 'Unknown research project' in \
            _errors(excinfo)['research_project'][0]

    def test_a_dataset_is_not_a_project(self, world):
        other = world.make_dataset(world.alpha_editor, world.alpha)
        with pytest.raises(tk.ValidationError):
            world.make_dataset(world.alpha_editor, world.alpha,
                               research_project=other['id'])

    def test_deleted_project_cannot_be_linked(self, world):
        project = world.make_project(world.alpha_editor, world.alpha)
        world.call('package_delete', world.alpha_editor, id=project['id'])
        with pytest.raises(tk.ValidationError):
            world.make_dataset(world.alpha_editor, world.alpha,
                               research_project=project['id'])

    def test_existing_link_survives_an_edit_by_a_non_linker(self, world):
        """A sysadmin linked gamma's dataset; gamma's editor, who could not
        have made the link, can still edit the dataset."""
        ds = world.make_dataset(world.sysadmin, world.gamma)
        world.call('package_patch', world.gamma_editor, id=ds['id'],
                   title='Renamed')
        shown = world.call('package_show', world.gamma_editor, id=ds['id'])
        assert shown['title'] == 'Renamed'
        assert shown['research_project'] == world.project['id']

    def test_switching_to_another_project_is_checked(self, world):
        ds = world.make_dataset(world.gamma_editor, world.gamma,
                                research_project=world.make_project(
                                    world.gamma_editor, world.gamma)['id'])
        with pytest.raises(tk.ValidationError) as excinfo:
            world.call('package_patch', world.gamma_editor, id=ds['id'],
                       research_project=world.project['id'])
        assert DENIED in _errors(excinfo)['research_project']

    def test_leaving_an_org_removes_the_right(self, world):
        world.call('organization_member_delete', world.sysadmin,
                   id=world.beta['id'], username=world.beta_editor['name'])
        other_org = world.factories.Organization(users=[
            {'name': world.beta_editor['name'], 'capacity': 'editor'}])
        with pytest.raises(tk.ValidationError):
            world.make_dataset(world.beta_editor, other_org)


class TestProjectRequired(object):

    def test_dataset_needs_a_project(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_dataset(world.alpha_editor, world.alpha,
                               research_project='')
        assert 'research_project' in _errors(excinfo)

    def test_harvested_dataset_needs_no_project(self, world):
        ds = world.make_dataset(world.sysadmin, world.gamma,
                                research_project='',
                                rewi_harvest_source='https://example.org/'
                                                    'catalog.ttl')
        assert not ds.get('research_project')

    def test_harvested_dataset_skips_the_link_check(self, world):
        """gamma_editor may not link world.project (see TestLinkRule), but
        a harvest import may: the record's link came from the source
        catalogue. Only harvest imports may set rewi_harvest_source
        (dcat.validators.rewi_harvest_source_guard), so the call carries the
        flag dcat.actions sets for them."""
        from ckan.tests import helpers

        from ckanext.rewi_schemas.dcat.validators import HARVEST_CONTEXT_FLAG
        context = context_for(world.gamma_editor)
        context[HARVEST_CONTEXT_FLAG] = True
        data = {'name': unique('dataset'), 'title': 'A harvested dataset',
                'owner_org': world.gamma['id'],
                'rewi_package_type': 'unvalidated',
                'rewi_unvalidated_ack': 'true', 'rewi_access_tier': 'public',
                'rewi_location_precision': 'county',
                'research_project': world.project['id'],
                'rewi_harvest_source': 'https://example.org/'}
        ds = helpers.call_action('package_create', context, **data)
        assert ds['research_project'] == world.project['id']
        assert ds['rewi_harvest_source'] == 'https://example.org/'

    def test_pipeline_writes_are_exempt(self, world):
        """rewi_schemas' own status writes (rewi_internal) never fail on a
        dataset created before projects were required."""
        ds = world.make_dataset(world.sysadmin, world.gamma,
                                research_project='',
                                rewi_harvest_source='https://example.org/')
        pkg = model.Package.get(ds['id'])
        del pkg.extras['rewi_harvest_source']
        model.Session.commit()
        site = tk.get_action('get_site_user')({'ignore_auth': True}, {})
        tk.get_action('package_patch')(
            {'user': site['name'], 'ignore_auth': True,
             'rewi_internal': True}, {'id': ds['id'], 'title': 'Status'})
        assert model.Package.get(ds['id']).title == 'Status'


# -- projects -----------------------------------------------------------------

class TestProjectFields(object):

    def test_tier_defaults_to_public_and_partners_are_ids(self, world):
        project = world.call('package_show', world.alpha_editor,
                             id=world.project['id'])
        assert project['type'] == 'project'
        assert project['rewi_access_tier'] == 'public'
        assert project['partner_orgs'] == [world.beta['id']]
        assert project['project_members'] == [
            {'user': world.listed['name'], 'role': 'Co-I'}]

    def test_api_create_without_tier_is_public(self, world):
        project = world.make_project(world.alpha_editor, world.alpha,
                                     rewi_access_tier='')
        assert project['rewi_access_tier'] == 'public'
        data = {'name': 'no-tier-project', 'title': 'No tier',
                'owner_org': world.alpha['id']}
        project = world.call('package_create', world.alpha_editor,
                             type='project', **data)
        assert project['rewi_access_tier'] == 'public'

    def test_update_without_tier_keeps_the_stored_tier(self, world):
        """A client leaving the tier out of package_update must not turn a
        Restricted Access project public."""
        project = world.make_project(world.alpha_editor, world.alpha,
                                     rewi_access_tier='meta_only')
        sent = {key: value for key, value in project.items()
                if key != 'rewi_access_tier'}
        sent['title'] = 'Renamed'
        world.call('package_update', world.alpha_editor, **sent)
        shown = world.call('package_show', world.alpha_editor,
                           id=project['id'])
        assert shown['title'] == 'Renamed'
        assert shown['rewi_access_tier'] == 'meta_only'

    def test_unknown_member_is_rejected(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_project(world.alpha_editor, world.alpha,
                               project_members=[{'user': 'nobody-here',
                                                 'role': 'PI'}])
        assert 'project_members' in _errors(excinfo)

    def test_member_given_by_id_is_stored_by_name(self, world):
        project = world.make_project(
            world.alpha_editor, world.alpha,
            project_members=[{'user': world.outsider['id'], 'role': 'PI'}])
        assert project['project_members'][0]['user'] == \
            world.outsider['name']

    def test_blank_member_groups_are_dropped(self, world):
        project = world.make_project(
            world.alpha_editor, world.alpha, project_members=[
                {'user': '', 'role': ''},
                {'user': world.outsider['name'], 'role': 'PI'},
                {'user': ' ', 'role': ''}])
        assert project['project_members'] == [
            {'user': world.outsider['name'], 'role': 'PI'}]

    def test_unknown_partner_org(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_project(world.alpha_editor, world.alpha,
                               partner_orgs=['no-such-org'])
        assert 'partner_orgs' in _errors(excinfo)

    def test_lead_org_is_not_its_own_partner(self, world):
        project = world.make_project(
            world.alpha_editor, world.alpha,
            partner_orgs=[world.alpha['name'], world.gamma['id']])
        assert project['partner_orgs'] == [world.gamma['id']]

    def test_bad_role(self, world):
        with pytest.raises(tk.ValidationError):
            world.make_project(world.alpha_editor, world.alpha,
                               project_members=[{'user': world.listed['name'],
                                                 'role': 'Boss'}])


# -- papers -------------------------------------------------------------------

class TestPapers(object):

    def test_doi_is_normalised_and_tier_forced_public(self, world):
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 doi='https://doi.org/10.1002/JWMG.22001',
                                 rewi_access_tier='private')
        assert paper['doi'] == '10.1002/jwmg.22001'
        assert paper['rewi_access_tier'] == 'public'
        assert paper['private'] is False

    def test_doi_is_unique_whatever_its_spelling(self, world):
        first = world.make_paper(world.alpha_editor, world.alpha,
                                 doi='10.1002/jwmg.22001')
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.beta_editor, world.beta,
                             doi='doi:10.1002/JWMG.22001')
        message = _errors(excinfo)['doi'][0]
        assert 'already in the portal' in message
        assert first['name'] in message

    def test_a_paper_keeps_its_own_doi_on_update(self, world):
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 doi='10.1002/jwmg.22001')
        world.call('package_patch', world.alpha_editor, id=paper['id'],
                   title='New title')

    def test_deleted_paper_frees_its_doi(self, world):
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 doi='10.1002/jwmg.22001')
        world.call('package_delete', world.alpha_editor, id=paper['id'])
        world.make_paper(world.alpha_editor, world.alpha,
                         doi='10.1002/jwmg.22001')

    def test_invalid_doi(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.alpha_editor, world.alpha, doi='12345')
        assert 'Not a DOI' in _errors(excinfo)['doi'][0]

    def test_papers_without_doi_are_allowed(self, world):
        world.make_paper(world.alpha_editor, world.alpha)
        world.make_paper(world.alpha_editor, world.alpha, doi='')

    def test_citation_is_generated(self, world):
        paper = world.make_paper(
            world.alpha_editor, world.alpha, title='Birds and solar',
            year='2021', journal='Ecosphere', doi='10.1002/ecs2.1',
            authors=[{'name': 'Jane Doe', 'orcid': 'https://orcid.org/'
                      '0000-0002-1825-0097', 'affiliation': 'REWI'},
                     {'name': '', 'orcid': '', 'affiliation': ''}])
        assert paper['citation'] == ('Jane Doe (2021). Birds and solar. '
                                     'Ecosphere. https://doi.org/'
                                     '10.1002/ecs2.1')
        assert paper['authors'] == [{'name': 'Jane Doe',
                                     'orcid': '0000-0002-1825-0097',
                                     'affiliation': 'REWI'}]

    def test_bad_orcid_and_year(self, world):
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.alpha_editor, world.alpha, year='21',
                             authors=[{'name': 'A',
                                       'orcid': '0000-0002-1825-0098'}])
        errors = _errors(excinfo)
        assert 'year' in errors and 'authors' in errors

    def test_paper_links_projects_under_the_same_rule(self, world):
        paper = world.make_paper(world.beta_editor, world.beta,
                                 research_projects=[world.project['name']])
        assert paper['research_projects'] == [world.project['id']]
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.gamma_editor, world.gamma,
                             research_projects=world.project['id'])
        assert DENIED in _errors(excinfo)['research_projects']

    def test_related_datasets_resolve_names_and_urls(self, world):
        ds = world.make_dataset(world.alpha_editor, world.alpha)
        paper = world.make_paper(
            world.alpha_editor, world.alpha,
            related_datasets='https://portal.example.org/dataset/{}\n{}'
            .format(ds['name'], ds['id']))
        assert paper['related_datasets'] == [ds['id']]

    def test_private_dataset_of_another_org_cannot_be_named(self, world):
        hidden = world.make_dataset(world.alpha_editor, world.alpha,
                                    rewi_access_tier='private', private=True)
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.gamma_editor, world.gamma,
                             related_datasets=[hidden['name']])
        assert _errors(excinfo)['related_datasets'] == [
            'Unknown dataset: {}'.format(hidden['name'])]

    def test_pdf_only_for_open_access(self, world):
        resource = {'url': 'https://example.org/paper.pdf', 'name': 'PDF',
                    'format': 'PDF'}
        with pytest.raises(tk.ValidationError) as excinfo:
            world.make_paper(world.alpha_editor, world.alpha,
                             resources=[resource])
        assert 'open_access' in _errors(excinfo)
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 open_access='true', resources=[resource])
        assert paper['open_access'] is True
        assert len(paper['resources']) == 1


def test_validators_store_json_lists(world):
    """List fields are stored as JSON text in package extras and come back
    as lists from package_show (scheming_load_json)."""
    paper = world.make_paper(world.beta_editor, world.beta,
                             research_projects=[world.project['id']])
    stored = model.Package.get(paper['id']).extras['research_projects']
    assert json.loads(stored) == [world.project['id']]
