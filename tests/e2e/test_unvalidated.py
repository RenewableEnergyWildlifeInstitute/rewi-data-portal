"""Non-data-package data (R8, R9, R10; architecture.md 4.6).

The seeded ``demo-unvalidated-pdf`` (a PDF, ``rewi_package_type =
unvalidated``) and ``demo-harvested-record`` (a harvested-like record):

- R9: the warning is on the dataset page, the resource page and the
  search card, and the computed status is ``unvalidated``;
- R10: the file is a blob only: no DataStore table, no Warehouse load.
"""
import html
import re

import pytest

from portal import ANONYMOUS, PLAN

pytestmark = pytest.mark.portal

WARNING = ('Unvalidated data: these files have not been checked against a '
           'REWI data-package schema.')
WAREHOUSE_NOTE = 'not included in the Wildlife Evidence Warehouse'


@pytest.fixture(scope='module')
def unvalidated(portal):
    return portal.call(PLAN.SYSADMIN, 'package_show',
                       {'id': PLAN.UNVALIDATED_DATASET}, get=True)


def _text(response) -> str:
    """The page as plain text: tags dropped, whitespace collapsed."""
    text = re.sub(r'<[^>]+>', ' ', response.text)
    return ' '.join(html.unescape(text).split())


def test_status_is_unvalidated(portal, unvalidated):
    assert unvalidated['rewi_package_type'] == PLAN.UNVALIDATED
    assert unvalidated['rewi_package_validation_status'] == 'unvalidated'
    # Any logged-in user may read a PUBLIC dataset's report (E7).
    shown = portal.call(PLAN.OUTSIDER, 'rewi_package_validation_show',
                        {'id': unvalidated['id']}, get=True)
    assert shown['status'] == 'unvalidated'


@pytest.mark.parametrize('user', [ANONYMOUS, PLAN.OUTSIDER])
def test_warning_on_dataset_and_resource_pages(portal, unvalidated, user):
    page = portal.get(user, '/dataset/{}'.format(unvalidated['name']))
    assert page.status_code == 200
    assert WARNING in _text(page)
    assert WAREHOUSE_NOTE in _text(page)
    resource = unvalidated['resources'][0]
    page = portal.get(user, '/dataset/{}/resource/{}'.format(
        unvalidated['name'], resource['id']))
    assert page.status_code == 200
    assert WARNING in _text(page)


def test_warning_on_search_results(portal, unvalidated):
    page = portal.get(ANONYMOUS, '/search', params={
        'q': 'name:{}'.format(unvalidated['name'])})
    assert page.status_code == 200
    text = _text(page)
    assert unvalidated['title'] in text
    assert 'Unvalidated data' in text or 'UNVALIDATED' in text


def test_no_datastore_table(portal, unvalidated):
    for resource in unvalidated['resources']:
        assert not resource.get('datastore_active')
        response = portal.action(PLAN.SYSADMIN, 'datastore_search', {
            'resource_id': resource['id'], 'limit': 1}, get=True)
        assert response.status_code == 404, response.text[:200]


def test_no_warehouse_rows(portal, unvalidated):
    loads = portal.call(PLAN.SYSADMIN, 'rewi_warehouse_load_list',
                        {'package_id': unvalidated['id']}, get=True)
    assert loads == []
    assert not unvalidated.get('rewi_warehouse_load_id')


def test_download_still_gated(portal, unvalidated):
    """Blobs follow the same tier rule (R2): login first."""
    resource = unvalidated['resources'][0]
    response = portal.get(ANONYMOUS, '/dataset/{}/resource/{}/download'
                          .format(unvalidated['name'], resource['id']))
    assert response.status_code in (302, 303)
    response = portal.get(PLAN.OUTSIDER, '/dataset/{}/resource/{}/download'
                          .format(unvalidated['name'], resource['id']))
    assert response.status_code == 200
    assert response.content.startswith(b'%PDF')


def test_harvested_record(portal):
    pkg = portal.call(ANONYMOUS, 'package_show',
                      {'id': PLAN.HARVESTED_DATASET}, get=True)
    assert pkg['rewi_harvest_source'] == PLAN.HARVEST_SOURCE
    assert pkg['rewi_package_type'] == PLAN.UNVALIDATED
    assert not pkg.get('rewi_unvalidated_ack')  # skipped for harvests
    page = portal.get(ANONYMOUS, '/dataset/{}'.format(pkg['name']))
    text = _text(page)
    assert WARNING in text
    assert 'Harvested from' in text
    loads = portal.call(PLAN.SYSADMIN, 'rewi_warehouse_load_list',
                        {'package_id': pkg['id']}, get=True)
    assert loads == []
