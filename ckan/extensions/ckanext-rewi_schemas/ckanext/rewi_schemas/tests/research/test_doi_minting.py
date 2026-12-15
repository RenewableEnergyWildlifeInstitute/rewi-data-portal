# encoding: utf-8
"""DOI minting against a real CKAN, with DataCite faked
(research/minting.py, views.doi_landing / dataset_doi)."""
import json

import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.model as model  # noqa: E402
import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from ckanext.rewi_schemas.research import datacite, minting  # noqa: E402

from .conftest import PLUGINS, ckan_markers, context_for  # noqa: E402

#: With the theme: its "At a glance" box shows the DOI.
pytestmark = ckan_markers('rewi_theme ' + PLUGINS) + [
    pytest.mark.ckan_config('rewi.doi.enabled', 'true'),
    pytest.mark.ckan_config('rewi.doi.prefix', '10.80000'),
    pytest.mark.ckan_config('rewi.doi.repository_id', 'REWI.TEST'),
    pytest.mark.ckan_config('rewi.doi.publisher',
                            'Renewable Energy Wildlife Institute'),
    pytest.mark.usefixtures('doi_table', 'fake_datacite', 'inline_jobs'),
]


@pytest.fixture
def doi_table(research_db, migrate_db_for):
    migrate_db_for('rewi_research')


class FakeDataCite(object):
    """Stands in for datacite.Client; records every call."""

    def __init__(self):
        self.calls = []
        self.dois = {}
        self.fail = None
        self.counter = 0

    def _record(self, name, *args):
        if self.fail:
            raise datacite.DataCiteError(self.fail)
        self.calls.append((name,) + args)

    def create_draft(self, attrs):
        self._record('create_draft', attrs)
        self.counter += 1
        doi = '10.80000/rewi-{}'.format(self.counter)
        self.dois[doi] = 'draft'
        return doi

    def update(self, doi, attrs, url, event=None):
        self._record('update', doi, attrs, url, event)

    def publish(self, doi, attrs, url):
        self._record('publish', doi, attrs, url)
        self.dois[doi] = 'findable'

    def hide(self, doi):
        self._record('hide', doi)
        self.dois[doi] = 'registered'

    def delete_draft(self, doi):
        self._record('delete_draft', doi)
        del self.dois[doi]

    def names(self):
        return [c[0] for c in self.calls]


@pytest.fixture
def fake_datacite(monkeypatch):
    fake = FakeDataCite()
    monkeypatch.setattr(minting, 'make_client', lambda: fake)
    monkeypatch.setenv(minting.PASSWORD_ENV, 'test-password')
    return fake


@pytest.fixture
def inline_jobs(monkeypatch):
    """Background jobs run at once."""
    monkeypatch.setattr(tk, 'enqueue_job',
                        lambda fn, args=None, kwargs=None, **kw:
                        fn(*(args or []), **(kwargs or {})))


def _call(action, user, **data):
    return helpers.call_action(action, context_for(user), **data)


@pytest.fixture
def dataset(world):
    return world.make_dataset(
        world.alpha_editor, world.alpha, title='Pronghorn camera traps',
        notes='Cameras at a solar facility.', author='Doe, Jane',
        contact_email='team@example.org', rewi_states=['WY'],
        rewi_taxa=['Antilocapra americana'])


class TestMinting(object):

    def test_reserve_then_publish(self, app, world, dataset, fake_datacite):
        row = _call('rewi_doi_reserve', world.sysadmin, id=dataset['id'])
        assert row['state'] == 'draft'
        doi = row['doi']
        assert fake_datacite.names() == ['create_draft', 'update']
        url = fake_datacite.calls[1][3]
        assert url == 'http://test.ckan.net/doi/' + doi
        # A draft is not shown to anyone yet.
        shown = helpers.call_action('package_show', id=dataset['id'])
        assert 'rewi_doi' not in shown and not shown.get('doi')

        row = _call('rewi_doi_publish', world.sysadmin, id=dataset['id'])
        assert row['state'] == 'findable'
        assert fake_datacite.dois[doi] == 'findable'
        attrs = fake_datacite.calls[-1][2]
        assert attrs['titles'] == [{'title': 'Pronghorn camera traps'}]
        assert attrs['creators'][0]['name'] == 'Doe, Jane'
        assert 'team@example.org' not in json.dumps(attrs)

        shown = helpers.call_action('package_show', id=dataset['id'])
        assert shown['doi'] == doi
        assert shown['rewi_doi'] == {'doi': doi, 'state': 'findable',
                                     'url': 'https://doi.org/' + doi}
        found = helpers.call_action('package_search',
                                    fq='id:{}'.format(dataset['id']))
        assert found['results'][0]['doi'] == doi
        body = app.get('/dataset/{}'.format(dataset['name'])).body
        assert 'data-testid="minted-doi"' in body
        assert 'https://doi.org/' + doi in body

    def test_publish_in_one_step(self, world, dataset, fake_datacite):
        row = _call('rewi_doi_publish', world.sysadmin, id=dataset['id'])
        assert row['state'] == 'findable'
        assert fake_datacite.names() == ['create_draft', 'update', 'publish']

    def test_only_sysadmins(self, world, dataset, fake_datacite):
        for user in (world.alpha_editor, world.outsider, None):
            for action in ('rewi_doi_reserve', 'rewi_doi_publish',
                           'rewi_doi_withdraw', 'rewi_doi_delete_draft',
                           'rewi_doi_preview'):
                with pytest.raises(tk.NotAuthorized):
                    _call(action, user, id=dataset['id'], reason='x')
        assert fake_datacite.calls == []

    def test_switched_off(self, world, dataset, fake_datacite, monkeypatch):
        monkeypatch.setitem(tk.config, 'rewi.doi.enabled', 'false')
        with pytest.raises(tk.ValidationError):
            _call('rewi_doi_reserve', world.sysadmin, id=dataset['id'])
        assert fake_datacite.calls == []

    def test_datacite_error_changes_nothing(self, world, dataset,
                                            fake_datacite):
        fake_datacite.fail = 'DataCite answered 500: down'
        with pytest.raises(tk.ValidationError) as excinfo:
            _call('rewi_doi_reserve', world.sysadmin, id=dataset['id'])
        assert 'down' in str(excinfo.value.error_dict)
        assert minting.row_for_package(dataset['id']) is None

    def test_delete_draft(self, world, dataset, fake_datacite):
        doi = _call('rewi_doi_reserve', world.sysadmin,
                    id=dataset['id'])['doi']
        _call('rewi_doi_delete_draft', world.sysadmin, id=dataset['id'])
        assert doi not in fake_datacite.dois
        assert minting.row_for_package(dataset['id']) is None
        _call('rewi_doi_publish', world.sysadmin, id=dataset['id'])
        with pytest.raises(tk.ValidationError):
            _call('rewi_doi_delete_draft', world.sysadmin, id=dataset['id'])


class TestEligibility(object):

    def _problems(self, world, pkg):
        return _call('rewi_doi_show', world.sysadmin, id=pkg['id'])

    def test_private_dataset(self, world, fake_datacite):
        hidden = world.make_dataset(world.alpha_editor, world.alpha,
                                    rewi_access_tier='private',
                                    private=True)
        status = self._problems(world, hidden)
        assert not status['eligible'] and status['problems']
        with pytest.raises(tk.ValidationError):
            _call('rewi_doi_reserve', world.sysadmin, id=hidden['id'])

    def test_meta_only_dataset_is_eligible(self, world):
        restricted = world.make_dataset(world.alpha_editor, world.alpha,
                                        rewi_access_tier='meta_only')
        assert self._problems(world, restricted)['eligible']

    def test_harvested_dataset(self, world):
        harvested = world.make_dataset(world.sysadmin, world.alpha,
                                       rewi_harvest_source='https://x.org')
        assert not self._problems(world, harvested)['eligible']

    def test_projects_get_none(self, world):
        status = self._problems(world, world.project)
        assert not status['eligible']

    def test_paper_with_a_publisher_doi_keeps_it(self, world):
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 doi='10.1002/jwmg.22001')
        status = self._problems(world, paper)
        assert not status['eligible']
        assert '10.1002/jwmg.22001' in ' '.join(status['problems'])

    def test_paper_without_doi(self, world, fake_datacite):
        paper = world.make_paper(
            world.alpha_editor, world.alpha, title='Grey literature',
            year='2025', authors=[{'name': 'Doe, Jane',
                                   'orcid': '0000-0002-1825-0097'}])
        row = _call('rewi_doi_publish', world.sysadmin, id=paper['id'])
        attrs = fake_datacite.calls[-1][2]
        assert attrs['types']['resourceTypeGeneral'] == 'Text'
        assert attrs['publicationYear'] == 2025
        assert attrs['creators'][0]['nameIdentifiers']
        shown = helpers.call_action('package_show', id=paper['id'])
        assert shown['doi'] == row['doi']


class TestAfterPublishing(object):

    @pytest.fixture
    def published(self, world, dataset):
        _call('rewi_doi_publish', world.sysadmin, id=dataset['id'])
        return minting.row_for_package(dataset['id']).doi

    def test_edits_are_sent(self, world, dataset, published, fake_datacite):
        before = len(fake_datacite.calls)
        _call('package_patch', world.alpha_editor, id=dataset['id'],
              title='Pronghorn camera traps, 2024')
        sent = fake_datacite.calls[before:]
        assert [c[0] for c in sent] == ['update']
        assert sent[0][2]['titles'] == [
            {'title': 'Pronghorn camera traps, 2024'}]
        row = minting.row_for_package(dataset['id'])
        assert not row.sync_pending and row.last_error is None
        # An edit that changes nothing DataCite sees sends nothing.
        before = len(fake_datacite.calls)
        _call('package_patch', world.alpha_editor, id=dataset['id'],
              contact_name='Someone')
        assert len(fake_datacite.calls) == before

    def test_failed_sync_is_kept_for_the_nightly_run(
            self, world, dataset, published, fake_datacite):
        fake_datacite.fail = 'DataCite could not be reached (Timeout)'
        _call('package_patch', world.alpha_editor, id=dataset['id'],
              title='Changed while DataCite was down')
        row = minting.row_for_package(dataset['id'])
        assert row.sync_pending and 'Timeout' in row.last_error
        fake_datacite.fail = None
        assert minting.sync(dataset['id']) is None
        assert not minting.row_for_package(dataset['id']).sync_pending

    def test_editor_cannot_make_it_private_or_delete_it(
            self, world, dataset, published):
        with pytest.raises(tk.ValidationError) as excinfo:
            _call('package_patch', world.alpha_editor, id=dataset['id'],
                  rewi_access_tier='private')
        assert published in str(excinfo.value.error_dict)
        with pytest.raises(tk.NotAuthorized):
            _call('package_delete', world.alpha_editor, id=dataset['id'])

    def test_withdraw_then_tombstone(self, app, world, dataset, published,
                                     fake_datacite):
        resp = app.get('/doi/' + published, follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers['Location'].endswith(
            '/dataset/{}'.format(dataset['name']))
        with pytest.raises(tk.ValidationError):
            _call('rewi_doi_withdraw', world.sysadmin, id=dataset['id'])
        _call('rewi_doi_withdraw', world.sysadmin, id=dataset['id'],
              reason='Data retracted by the owner.')
        assert fake_datacite.dois[published] == 'registered'
        _call('package_patch', world.alpha_editor, id=dataset['id'],
              rewi_access_tier='private', private=True, research_project='',
              title='New private title')
        _call('package_delete', world.alpha_editor, id=dataset['id'])
        resp = app.get('/doi/' + published.upper(), status=410)
        assert 'data-testid="doi-tombstone"' in resp.body
        assert 'Pronghorn camera traps' in resp.body
        assert 'Data retracted by the owner.' in resp.body
        assert 'New private title' not in resp.body

    def test_landing_for_a_record_gone_private(self, app, world, dataset,
                                               published):
        _call('package_patch', world.sysadmin, id=dataset['id'],
              rewi_access_tier='private', private=True, research_project='')
        app.get('/doi/' + published, status=410)

    def test_paper_doi_cannot_be_claimed_or_replaced(self, world,
                                                     fake_datacite):
        paper = world.make_paper(world.alpha_editor, world.alpha,
                                 title='Report')
        doi = _call('rewi_doi_publish', world.sysadmin,
                    id=paper['id'])['doi']
        with pytest.raises(tk.ValidationError):
            _call('package_patch', world.alpha_editor, id=paper['id'],
                  doi='10.1002/other')
        # Saving the form as shown (with the minted DOI) is fine.
        _call('package_patch', world.alpha_editor, id=paper['id'], doi=doi)
        with pytest.raises(tk.ValidationError):
            world.make_paper(world.alpha_editor, world.alpha, doi=doi)


class TestPages(object):

    def _headers(self, user):
        return {'Authorization': factories.APIToken(
            user=user['name'])['token']}

    def test_doi_page_for_sysadmins_only(self, app, world, dataset):
        url = '/dataset/{}/doi'.format(dataset['name'])
        app.get(url, headers=self._headers(world.alpha_editor), status=403)
        body = app.get(url, headers=self._headers(world.sysadmin)).body
        assert 'data-testid="doi-reserve"' in body
        assert 'data-testid="doi-preview"' in body
        assert 'Pronghorn camera traps' in body
        page = app.get('/dataset/{}'.format(dataset['name']),
                       headers=self._headers(world.sysadmin)).body
        assert 'data-testid="manage-doi"' in page
        page = app.get('/dataset/{}'.format(dataset['name']),
                       headers=self._headers(world.alpha_editor)).body
        assert 'data-testid="manage-doi"' not in page

    def test_publish_from_the_page(self, app, world, dataset,
                                   fake_datacite):
        url = '/dataset/{}/doi'.format(dataset['name'])
        resp = app.post(url, data={'op': 'publish'},
                        headers=self._headers(world.sysadmin),
                        follow_redirects=False)
        assert resp.status_code == 302
        assert minting.row_for_package(dataset['id']).state == 'findable'
        body = app.get(url, headers=self._headers(world.sysadmin)).body
        assert 'data-testid="doi-withdraw-form"' in body

    def test_unknown_doi(self, app):
        app.get('/doi/10.80000/nothing', status=404)

    def test_draft_does_not_resolve(self, app, world, dataset):
        doi = _call('rewi_doi_reserve', world.sysadmin,
                    id=dataset['id'])['doi']
        app.get('/doi/' + doi, follow_redirects=False, status=302)
        hidden_row = minting.row_for_package(dataset['id'])
        model.Session.delete(hidden_row)
        model.Session.commit()
        app.get('/doi/' + doi, status=404)
