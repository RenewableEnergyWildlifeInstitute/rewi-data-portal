"""End-to-end suite: the release gate (architecture.md 15, risk 2).

Runs against a live portal after ``make up && make seed``::

    docker compose ... exec -T ckan ckan rewi-seed tokens > /tmp/tokens.json
    PORTAL_URL=https://localhost REWI_E2E_VERIFY_TLS=false \\
      REWI_E2E_TOKENS=/tmp/tokens.json pytest tests/e2e

Environment:

- ``PORTAL_URL`` (or ``REWI_E2E_BASE_URL``, as ``make e2e`` passes it): the
  portal's public URL, through the Caddy proxy, so /apps/ and header
  stripping are part of what is tested.
- ``REWI_E2E_TOKENS`` or ``REWI_SEED_PASSWORD[_<USER>]``: see portal.py.
- ``REWI_E2E_VERIFY_TLS``: ``false`` for the dev CA, or a CA bundle path.
- ``REWI_E2E_ASYNC_TIMEOUT``: seconds to wait for worker jobs (600).

Tests marked ``portal`` are skipped when no URL is set (so the rule and
repository checks still run anywhere), and fail, not skip, when a URL is
set but the portal does not answer or was not seeded.
"""
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import portal as portal_mod  # noqa: E402
from portal import ANONYMOUS, PLAN, Portal  # noqa: E402

if portal_mod.FIXTURES_DIR not in sys.path:
    sys.path.insert(0, portal_mod.FIXTURES_DIR)


def pytest_configure(config):
    config.addinivalue_line('markers', 'portal: needs a running, seeded '
                                       'portal (PORTAL_URL)')
    config.addinivalue_line('markers', 'browser: needs Playwright and '
                                       'Chromium')
    config.addinivalue_line('markers', 'slow: waits for worker jobs')


def pytest_collection_modifyitems(config, items):
    if portal_mod.base_url():
        return
    skip = pytest.mark.skip(reason='PORTAL_URL / REWI_E2E_BASE_URL not set')
    for item in items:
        if 'portal' in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope='session')
def portal() -> Portal:
    url = portal_mod.base_url()
    if not url:
        pytest.skip('PORTAL_URL not set')
    client = Portal(url, portal_mod.tls_verify(), portal_mod.load_tokens())
    problem = client.reachable()
    if problem:
        pytest.fail('Portal at {} is not reachable: {}'.format(url, problem))
    try:
        client.call(PLAN.SYSADMIN, 'package_show',
                    {'id': PLAN.MATRIX_DATASETS[PLAN.PUBLIC]}, get=True)
    except portal_mod.ActionError as exc:
        pytest.fail('The portal is not seeded (run `make seed`): {}'.format(
            exc))
    return client


@pytest.fixture(scope='session')
def plan():
    return PLAN


@pytest.fixture
def throwaway_user(portal):
    """A fresh registered user with no organization, created by the
    sysadmin through the API (web sign-up has a CAPTCHA) and deleted
    afterwards. Yields ``(name, id)``; its token is registered on the
    portal client."""
    name = 'e2e-{}'.format(uuid.uuid4().hex[:10])
    created = portal.call(PLAN.SYSADMIN, 'user_create', {
        'name': name, 'email': '{}@example.org'.format(name),
        'password': uuid.uuid4().hex, 'fullname': 'E2E throwaway user'})
    token = portal.call(PLAN.SYSADMIN, 'api_token_create',
                        {'user': name, 'name': 'rewi-e2e'})['token']
    portal.add_token(name, token)
    try:
        yield name, created['id']
    finally:
        for org in PLAN.ORGS:
            portal.action(PLAN.SYSADMIN, 'organization_member_delete',
                          {'id': org.name, 'username': name})
        portal.action(PLAN.SYSADMIN, 'user_delete', {'id': name})


@pytest.fixture
def scratch_datasets(portal):
    """Datasets a test creates; deleted (Warehouse retraction runs on
    delete) and purged by the sysadmin afterwards."""
    names = []
    yield names
    for name in names:
        portal.action(PLAN.SYSADMIN, 'package_delete', {'id': name})
        portal.action(PLAN.SYSADMIN, 'dataset_purge', {'id': name})


def scratch_name(prefix: str) -> str:
    return 'e2e-{}-{}'.format(prefix, uuid.uuid4().hex[:8])


def anonymous() -> str:
    return ANONYMOUS
