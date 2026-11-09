"""The access matrix through every channel (architecture.md 15, risk 2;
R2, R20, R21; enforcement points E1-E8, E15).

Every demo user x every object of ``expected_matrix.yaml`` (a dataset,
project and paper per tier, all owned by alpha-energy) x every channel
that hands out file contents or file locations. Each test walks one
channel over the whole grid and reports every mismatch at once, so one run
shows the full extent of a leak.
"""
import os
import re
from dataclasses import dataclass
from typing import Dict, List

import pytest

from matrix_rule import KIND_CHANNELS, load_expected
from portal import ANONYMOUS, PLAN, ActionError, is_login_redirect

pytestmark = pytest.mark.portal

EXPECTED = load_expected()
USERS = list(PLAN.MATRIX_USERS)
OBJECTS = list(EXPECTED['objects'])
DATASETS = [n for n in OBJECTS if EXPECTED['objects'][n]['kind'] ==
            'dataset']


@dataclass
class Target:
    name: str
    kind: str
    tier: str
    id: str
    resource_id: str
    stored_url: str
    filename: str

    @property
    def gated_suffix(self) -> str:
        return '/resource/{}/download'.format(self.resource_id)


@pytest.fixture(scope='module')
def world(portal) -> Dict[str, Target]:
    """Each matrix object as the sysadmin sees it (the stored URLs), with a
    DataStore table behind every dataset resource: xloader normally makes
    one; when it has not (yet), a one-row table is created so E6 has
    something to protect."""
    targets = {}
    for name in OBJECTS:
        spec = EXPECTED['objects'][name]
        pkg = portal.call(PLAN.SYSADMIN, 'package_show', {'id': name},
                          get=True)
        resource = next((r for r in pkg['resources']
                         if r['name'] == spec['resource']), None)
        assert resource is not None, '{} has no resource {!r}'.format(
            name, spec['resource'])
        url = resource['url']
        targets[name] = Target(name, spec['kind'], spec['tier'], pkg['id'],
                               resource['id'], url,
                               url.rstrip('/').rsplit('/', 1)[-1])
        if spec['kind'] == 'dataset':
            _ensure_datastore(portal, resource['id'])
    return targets


def _ensure_datastore(portal, resource_id: str) -> None:
    response = portal.action(PLAN.SYSADMIN, 'datastore_search',
                             {'resource_id': resource_id, 'limit': 1},
                             get=True)
    if response.status_code == 200:
        return
    portal.call(PLAN.SYSADMIN, 'datastore_create', {
        'resource_id': resource_id, 'force': True,
        'fields': [{'id': 'note', 'type': 'text'}],
        'records': [{'note': 'e2e matrix row'}]})


def _expected(name: str, user: str, channel: str) -> str:
    return EXPECTED['expected'][name][user][channel]


def _grid(channel: str, kinds=None):
    for name in OBJECTS:
        kind = EXPECTED['objects'][name]['kind']
        if channel not in KIND_CHANNELS[kind]:
            continue
        if kinds and kind not in kinds:
            continue
        for user in USERS:
            yield name, user, _expected(name, user, channel)


def _report(mismatches: List[str]) -> None:
    assert not mismatches, '{} mismatches:\n'.format(len(mismatches)) + \
        '\n'.join(mismatches)


def _check_download(response, want: str) -> bool:
    if want == 'login':
        return is_login_redirect(response)
    if want == 'deny':
        return response.status_code == 403
    return response.status_code == 200 and len(response.content) > 0


def test_download(portal, world):
    """E2: /<type>/<name>/resource/<id>/download, for datasets, projects
    and papers (the dataset_resource, project_resource and paper_resource
    blueprints)."""
    mismatches = []
    for name, user, want in _grid('download'):
        target = world[name]
        response = portal.get(user, '/{}/{}/resource/{}/download'.format(
            target.kind, target.name, target.resource_id))
        if not _check_download(response, want):
            mismatches.append('{} {}: want {}, got {} {}'.format(
                user, name, want, response.status_code,
                response.headers.get('Location', '')))
    _report(mismatches)


def test_download_named_and_core_route(portal, world):
    """E2 again, by id with the file name, plus CKAN's own
    /dataset/<id>/resource/<rid>/download for every type (the package in
    the URL never decides: the resource row does)."""
    mismatches = []
    for name, user, want in _grid('download_named'):
        target = world[name]
        for path in ('/{}/{}/resource/{}/download/{}'.format(
                target.kind, target.id, target.resource_id, target.filename),
                '/dataset/{}/resource/{}/download'.format(
                    target.id, target.resource_id)):
            response = portal.get(user, path)
            if not _check_download(response, want):
                mismatches.append('{} {}: want {}, got {}'.format(
                    user, path, want, response.status_code))
    _report(mismatches)


def test_resource_of_public_dataset_cannot_borrow_its_tier(portal, world):
    public = world[PLAN.MATRIX_DATASETS[PLAN.PUBLIC]]
    private = world[PLAN.MATRIX_DATASETS[PLAN.PRIVATE]]
    response = portal.get(PLAN.OUTSIDER, '/dataset/{}/resource/{}/download'
                          .format(public.name, private.resource_id))
    assert response.status_code in (403, 404), response.status_code


def _url_outcome(target: Target, url: str) -> str:
    if url == target.stored_url:
        return 'url'
    if url.endswith(target.gated_suffix):
        return 'redacted'
    return 'other:{}'.format(url)


def test_resource_show(portal, world):
    """E1 + E4."""
    mismatches = []
    for name, user, want in _grid('resource_show'):
        target = world[name]
        response = portal.action(user, 'resource_show',
                                 {'id': target.resource_id}, get=True)
        if response.status_code == 404:
            got = 'not_found'
        elif response.status_code == 200:
            got = _url_outcome(target, response.json()['result']['url'])
        else:
            got = 'HTTP {}'.format(response.status_code)
        if got != want:
            mismatches.append('{} {}: want {}, got {}'.format(user, name,
                                                              want, got))
    _report(mismatches)


def test_package_show(portal, world):
    """E1 + E4 on the dataset dict (every resource redacted the same way
    as resource_show)."""
    mismatches = []
    for name, user, want in _grid('package_show'):
        target = world[name]
        response = portal.action(user, 'package_show', {'id': target.id},
                                 get=True)
        if response.status_code == 404:
            got = 'not_found'
        elif response.status_code == 200:
            resource = next(r for r in response.json()['result']['resources']
                            if r['id'] == target.resource_id)
            got = _url_outcome(target, resource['url'])
        else:
            got = 'HTTP {}'.format(response.status_code)
        if got != want:
            mismatches.append('{} {}: want {}, got {}'.format(user, name,
                                                              want, got))
    _report(mismatches)


def test_package_search(portal, world):
    """E1 + E4 in search results (include_private, as the unified search
    page asks)."""
    mismatches = []
    for name, user, want in _grid('search'):
        target = world[name]
        result = portal.call(user, 'package_search', {
            'fq': '+dataset_type:{} +name:"{}"'.format(target.kind,
                                                       target.name),
            'include_private': True, 'rows': 5})
        rows = [r for r in result['results'] if r['id'] == target.id]
        if not rows:
            got = 'absent'
        else:
            resource = next(r for r in rows[0]['resources']
                            if r['id'] == target.resource_id)
            got = _url_outcome(target, resource['url'])
        if got != want:
            mismatches.append('{} {}: want {}, got {}'.format(user, name,
                                                              want, got))
    _report(mismatches)


def test_search_never_returns_res_url(portal, world):
    """E5: res_url is not indexed, and fl / facet.field are whitelisted for
    everyone but sysadmins."""
    mismatches = []
    for user in USERS:
        assert EXPECTED['users'][user]['search_res_url'] == 'never'
        response = portal.action(user, 'package_search', {
            'q': '*:*', 'include_private': True, 'rows': 50,
            'fl': 'id,res_url,urls', 'facet.field': ['res_url', 'urls'],
            'facet.limit': 50})
        if response.status_code != 200:
            # Refusing the request outright is as good as filtering it.
            continue
        result = response.json()['result']
        for row in result['results']:
            for key in ('res_url', 'urls'):
                if row.get(key):
                    mismatches.append('{}: {} in fl for {}'.format(
                        user, key, row.get('id')))
        for key in ('res_url', 'urls'):
            items = (result.get('search_facets') or {}).get(key, {}).get(
                'items') or []
            if items:
                mismatches.append('{}: {} facet has {} items'.format(
                    user, key, len(items)))
            if (result.get('facets') or {}).get(key):
                mismatches.append('{}: {} in facets'.format(user, key))
    _report(mismatches)


def test_datastore_search(portal, world):
    """E6 through the API."""
    mismatches = []
    for name, user, want in _grid('datastore_search'):
        response = portal.action(user, 'datastore_search', {
            'resource_id': world[name].resource_id, 'limit': 1}, get=True)
        ok = response.status_code == 200 if want == 'allow' else \
            response.status_code == 403
        if not ok:
            mismatches.append('{} {}: want {}, got {}'.format(
                user, name, want, response.status_code))
    _report(mismatches)


def test_table_metadata_is_sysadmin_only(portal, world):
    """E6: ``_table_metadata`` lists every DataStore table."""
    mismatches = []
    for user in USERS:
        want = EXPECTED['users'][user]['table_metadata']
        response = portal.action(user, 'datastore_search', {
            'resource_id': '_table_metadata', 'limit': 5}, get=True)
        ok = response.status_code == 200 if want == 'allow' else \
            response.status_code == 403
        if not ok:
            mismatches.append('{}: want {}, got {}'.format(
                user, want, response.status_code))
    _report(mismatches)


def test_datastore_dump(portal, world):
    """E6 through /datastore/dump (CKAN answers a refused dump with 404)."""
    mismatches = []
    for name, user, want in _grid('datastore_dump'):
        response = portal.get(user, '/datastore/dump/{}'.format(
            world[name].resource_id))
        if want == 'allow':
            ok = response.status_code == 200 and response.content
        else:
            ok = response.status_code in (403, 404) or \
                is_login_redirect(response)
        if not ok:
            mismatches.append('{} {}: want {}, got {}'.format(
                user, name, want, response.status_code))
    _report(mismatches)


def test_validation_report(portal, world):
    """E7: resource validation reports quote cell values."""
    mismatches = []
    for name, user, want in _grid('validation_report'):
        response = portal.action(user, 'resource_validation_show', {
            'resource_id': world[name].resource_id}, get=True)
        ok = response.status_code in (200, 404) if want == 'allow' else \
            response.status_code == 403
        if not ok:
            mismatches.append('{} {}: want {}, got {}'.format(
                user, name, want, response.status_code))
    _report(mismatches)


def test_package_validation_report(portal, world):
    """E7 for the package-level report: same rule as the files."""
    mismatches = []
    for name, user, want in _grid('validation_report'):
        response = portal.action(user, 'rewi_package_validation_show',
                                 {'id': world[name].id}, get=True)
        ok = response.status_code == 200 if want == 'allow' else \
            response.status_code == 403
        if not ok:
            mismatches.append('{} {}: want {}, got {}'.format(
                user, name, want, response.status_code))
    _report(mismatches)


def test_dcat_dataset(portal, world):
    """E15: /dataset/<id>.ttl. PRIVATE is never emitted, not even to
    members; META-ONLY has no downloadURL; a stored file URL never
    appears for a user who may not download it."""
    mismatches = []
    for name, user, want in _grid('dcat_dataset'):
        target = world[name]
        response = portal.get(user, '/dataset/{}.ttl'.format(target.name))
        if want == 'absent':
            if response.status_code not in (403, 404):
                mismatches.append('{} {}: private emitted ({})'.format(
                    user, name, response.status_code))
            continue
        if response.status_code != 200:
            mismatches.append('{} {}: HTTP {}'.format(
                user, name, response.status_code))
            continue
        text = response.text
        if want == 'no_download_url' and 'downloadURL' in text:
            mismatches.append('{} {}: META-ONLY downloadURL'.format(user,
                                                                    name))
        if want == 'no_download_url' and 'accessURL' not in text:
            mismatches.append('{} {}: no accessURL'.format(user, name))
        may_download = _expected(name, user, 'download') == 'allow'
        if not may_download and not target.stored_url.endswith(
                target.gated_suffix) and target.stored_url in text:
            mismatches.append('{} {}: stored URL leaked'.format(user, name))
    _report(mismatches)


def test_dcat_catalog(portal, world):
    """E15: /catalog.ttl lists PUBLIC and META-ONLY, never PRIVATE."""
    # No spaces in fq: ckanext-dcat 2.4.4 puts the query into the paging
    # URIs unencoded, and Turtle serialisation then fails (HTTP 500).
    prefix = os.path.commonprefix(DATASETS)
    assert prefix, DATASETS
    mismatches = []
    for user in USERS:
        response = portal.get(user, '/catalog.ttl', params={
            'fq': 'name:{}*'.format(prefix)})
        if response.status_code != 200:
            mismatches.append('{}: HTTP {}'.format(user,
                                                   response.status_code))
            continue
        for name in DATASETS:
            want = _expected(name, user, 'dcat_catalog')
            listed = world[name].id in response.text or \
                '/dataset/{}'.format(name) in response.text
            if listed != (want == 'listed'):
                mismatches.append('{} {}: want {}'.format(user, name, want))
            if _expected(name, user, 'download') != 'allow' and \
                    not world[name].stored_url.endswith(
                        world[name].gated_suffix) and \
                    world[name].stored_url in response.text:
                mismatches.append('{} {}: stored URL leaked'.format(user,
                                                                    name))
    _report(mismatches)


def test_previews_hidden_without_download_rights(portal, world):
    """E8: no resource view iframe for a user who may not download (views
    would show the rows)."""
    cases = ((ANONYMOUS, PLAN.MATRIX_DATASETS[PLAN.PUBLIC]),
             (PLAN.ADMIN_BETA, PLAN.MATRIX_DATASETS[PLAN.META_ONLY]),
             (PLAN.MANAGER_BETA, PLAN.MATRIX_DATASETS[PLAN.META_ONLY]))
    mismatches = []
    for user, name in cases:
        assert _expected(name, user, 'download') != 'allow'
        target = world[name]
        page = portal.get(user, '/dataset/{}/resource/{}'.format(
            target.name, target.resource_id))
        if page.status_code != 200:
            mismatches.append('{} {}: HTTP {}'.format(user, name,
                                                      page.status_code))
        elif re.search(r'<iframe[^>]*/view/', page.text):
            mismatches.append('{} {}: preview iframe shown'.format(user,
                                                                   name))
    _report(mismatches)


def test_grants_are_as_seeded(portal, world):
    """The matrix relies on the seed: outsider's grant is active, the
    expired one is not."""
    meta = world[PLAN.MATRIX_DATASETS[PLAN.META_ONLY]]
    grants = portal.call(PLAN.ADMIN_ALPHA, 'rewi_access_grant_list',
                         {'package_id': meta.id}, get=True)
    by_user = {}
    for grant in grants:
        user = (grant.get('user') or {}).get('name')
        by_user.setdefault(user, []).append(grant)
    assert PLAN.OUTSIDER in by_user, by_user.keys()
    try:
        active = portal.call(PLAN.ADMIN_ALPHA, 'rewi_access_grant_list',
                             {'package_id': meta.id, 'active_only': True},
                             get=True)
    except ActionError as exc:  # pragma: no cover - diagnostic
        pytest.fail(str(exc))
    active_users = {(g.get('user') or {}).get('name') for g in active}
    assert PLAN.OUTSIDER in active_users
    assert PLAN.MANAGER_BETA not in active_users
