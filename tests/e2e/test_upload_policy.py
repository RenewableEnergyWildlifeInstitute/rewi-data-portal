"""Who may upload, and what (R19; architecture.md 6.4 E9, E13).

- R19 / E9: a registered user outside every organization cannot create a
  dataset, nor can a Viewer; a Data Manager can.
- E13: META-ONLY and PRIVATE resources must be uploads: an external link
  cannot be gated, so it is refused.
"""
import pytest

from conftest import scratch_name
from portal import PLAN

pytestmark = pytest.mark.portal


def dataset_payload(name: str, tier: str = PLAN.META_ONLY, **extra):
    data = {
        'name': name, 'title': 'E2E upload policy ' + name,
        'owner_org': PLAN.ALPHA,
        'rewi_package_type': PLAN.CAMTRAP,
        'rewi_access_tier': tier,
        'license_id': {PLAN.PUBLIC: PLAN.PUBLIC_LICENSE,
                       PLAN.META_ONLY: PLAN.META_ONLY_LICENSE,
                       PLAN.PRIVATE: PLAN.PRIVATE_LICENSE}[tier],
        'rewi_location_precision': 'county',
        'research_project': PLAN.PROJECT_PUBLIC,
        'notes': 'Created and purged by tests/e2e.',
    }
    data.update(extra)
    return data


@pytest.mark.parametrize('user', [PLAN.OUTSIDER, PLAN.VIEWER_ALPHA,
                                  PLAN.ADMIN_BETA])
def test_cannot_create_dataset_in_alpha(portal, scratch_datasets, user):
    """R19: no upload without a Data Manager / Administrator role in the
    owning organization (admin_beta is an Administrator elsewhere)."""
    name = scratch_name('r19')
    scratch_datasets.append(name)
    response = portal.action(user, 'package_create', dataset_payload(name))
    assert response.status_code == 403, response.text[:300]
    assert portal.action(PLAN.SYSADMIN, 'package_show', {'id': name},
                         get=True).status_code == 404


def test_outsider_cannot_create_unowned_dataset(portal, scratch_datasets):
    name = scratch_name('r19-unowned')
    scratch_datasets.append(name)
    payload = dataset_payload(name)
    payload.pop('owner_org')
    response = portal.action(PLAN.OUTSIDER, 'package_create', payload)
    assert response.status_code in (403, 409), response.text[:300]
    assert portal.action(PLAN.SYSADMIN, 'package_show', {'id': name},
                         get=True).status_code == 404


def test_outsider_has_no_upload_form(portal):
    response = portal.get(PLAN.OUTSIDER, '/dataset/new')
    assert response.status_code in (302, 403), response.status_code
    if response.status_code == 302:
        assert '/dataset/new' not in response.headers.get('Location', '')


def test_data_manager_can_create(portal, scratch_datasets):
    name = scratch_name('r19-ok')
    scratch_datasets.append(name)
    created = portal.call(PLAN.MANAGER_ALPHA, 'package_create',
                          dataset_payload(name))
    assert created['rewi_access_tier'] == PLAN.META_ONLY


@pytest.mark.parametrize('tier', [PLAN.META_ONLY, PLAN.PRIVATE])
def test_restricted_link_only_resource_rejected(portal, scratch_datasets,
                                                tier):
    """E13, both when the link comes with the dataset and when it is added
    afterwards."""
    name = scratch_name('e13')
    scratch_datasets.append(name)
    link = {'name': 'remote', 'url': 'https://example.org/files/data.csv',
            'format': 'CSV'}
    response = portal.action(PLAN.MANAGER_ALPHA, 'package_create',
                             dataset_payload(name, tier,
                                             resources=[link]))
    assert response.status_code == 409, response.text[:300]
    assert 'url' in str(response.json()['error']).lower()

    portal.call(PLAN.MANAGER_ALPHA, 'package_create',
                dataset_payload(name, tier))
    response = portal.action(PLAN.MANAGER_ALPHA, 'resource_create',
                             dict(link, package_id=name))
    assert response.status_code == 409, response.text[:300]
    shown = portal.call(PLAN.SYSADMIN, 'package_show', {'id': name},
                        get=True)
    assert shown['resources'] == []


def test_public_link_resource_allowed(portal, scratch_datasets):
    """The E13 rule is for gated tiers only: a PUBLIC dataset may link."""
    name = scratch_name('e13-public')
    scratch_datasets.append(name)
    portal.call(PLAN.MANAGER_ALPHA, 'package_create',
                dataset_payload(name, PLAN.PUBLIC))
    created = portal.call(PLAN.MANAGER_ALPHA, 'resource_create', {
        'package_id': name, 'name': 'remote', 'format': 'PDF',
        'url': 'https://example.org/files/report.pdf',
        'validation_template': 'supplementary'})
    assert created['url'] == 'https://example.org/files/report.pdf'
