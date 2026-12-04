"""Accessibility (R7 with the contrast fixes of architecture.md 11): axe-core
on the home page, unified search, a dataset page and the organization
dashboard, with no serious or critical violations.

axe-core is pinned (version and sha256) and fetched once into
``tests/e2e/.cache/``; set ``REWI_AXE_JS`` to a local copy for offline
runs. Needs ``pip install playwright`` and ``python -m playwright install
chromium``.
"""
import hashlib
import json
import os
import urllib.request

import pytest

from portal import ANONYMOUS, PLAN

pytestmark = [pytest.mark.portal, pytest.mark.browser]

AXE_VERSION = '4.10.2'
AXE_URL = 'https://cdn.jsdelivr.net/npm/axe-core@{}/axe.min.js'.format(
    AXE_VERSION)
AXE_SHA256 = ('b511cd9dec01c76f4b2ad1723b66b6db37d4c2eb4ed199076e1829d9ee'
              '7b75e3')
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.cache')
#: Where failing pages' full axe results go (CI uploads this directory).
ARTIFACTS = os.environ.get('REWI_E2E_ARTIFACTS') or CACHE
SERIOUS = ('serious', 'critical')

PAGES = [
    ('home', ANONYMOUS, '/'),
    ('search', ANONYMOUS, '/search?q=camera'),
    ('search-organizations', ANONYMOUS,
     '/search?tab=organizations&q=alpha'),
    ('search-papers', ANONYMOUS, '/search?tab=papers'),
    ('dataset', ANONYMOUS, '/dataset/{}'.format(
        PLAN.MATRIX_DATASETS[PLAN.PUBLIC])),
    ('dashboard', PLAN.ADMIN_ALPHA, '/organization/{}/dashboard'.format(
        PLAN.ALPHA)),
]


def axe_source() -> str:
    path = os.environ.get('REWI_AXE_JS')
    if not path:
        path = os.path.join(CACHE, 'axe-{}.min.js'.format(AXE_VERSION))
        if not os.path.exists(path):
            os.makedirs(CACHE, exist_ok=True)
            with urllib.request.urlopen(AXE_URL, timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != AXE_SHA256:
                raise AssertionError('axe-core download does not match the '
                                     'pinned sha256')
            with open(path, 'wb') as handle:
                handle.write(data)
    with open(path, 'rb') as handle:
        data = handle.read()
    if not os.environ.get('REWI_AXE_JS') and \
            hashlib.sha256(data).hexdigest() != AXE_SHA256:
        raise AssertionError('cached axe-core does not match the pin')
    return data.decode('utf-8')


@pytest.fixture(scope='module')
def browser():
    sync_api = pytest.importorskip('playwright.sync_api')
    with sync_api.sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch()
        except Exception as exc:  # browsers not installed
            pytest.skip('Chromium not available: {}'.format(exc))
        yield instance
        instance.close()


def _summarise(violations) -> str:
    lines = []
    for v in violations:
        targets = ', '.join(' '.join(n.get('target', [])) for n in
                            v.get('nodes', [])[:3])
        lines.append('{} [{}] {} ({} nodes; e.g. {})'.format(
            v['id'], v['impact'], v['help'], len(v.get('nodes', [])),
            targets))
    return '\n'.join(lines)


@pytest.mark.parametrize('label,user,path', PAGES,
                         ids=[p[0] for p in PAGES])
def test_no_serious_violations(portal, browser, label, user, path):
    headers = {}
    if user != ANONYMOUS:
        headers['Authorization'] = portal.token(user)
    context = browser.new_context(
        ignore_https_errors=portal.verify is False,
        extra_http_headers=headers)
    try:
        page = context.new_page()
        response = page.goto(portal.abs(path), wait_until='networkidle')
        assert response is not None and response.status == 200, \
            '{} answered {}'.format(path, response and response.status)
        page.add_script_tag(content=axe_source())
        result = page.evaluate(
            """async () => await axe.run(document, {
                   runOnly: {type: 'tag',
                             values: ['wcag2a', 'wcag2aa', 'wcag21a',
                                      'wcag21aa']},
                   resultTypes: ['violations']})""")
    finally:
        context.close()
    serious = [v for v in result['violations'] if v.get('impact') in SERIOUS]
    if serious:
        try:
            os.makedirs(ARTIFACTS, exist_ok=True)
            with open(os.path.join(ARTIFACTS, 'axe-{}.json'.format(label)),
                      'w', encoding='utf-8') as handle:
                json.dump(serious, handle, indent=2)
        except OSError:
            pass  # the assertion message below still lists them
    assert not serious, '{}: {} serious violations\n{}'.format(
        path, len(serious), _summarise(serious))
