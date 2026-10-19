"""R32 guard: the portal accepts Frictionless data packages; it does not
deploy camera-trap management applications such as Trapper.

Reads the repository, not the portal, so it runs everywhere: no compose
file, image, build context or registered app may name Trapper. On a live
portal it also checks the app gallery.
"""
import glob
import os
import re

import pytest
import yaml

from portal import ANONYMOUS, REPO, base_url

FORBIDDEN = re.compile(r'trapper', re.IGNORECASE)
COMPOSE_FILES = sorted(glob.glob(os.path.join(REPO, 'deploy',
                                              'compose*.yaml')))


def _services(path):
    with open(path, encoding='utf-8') as handle:
        doc = yaml.safe_load(handle) or {}
    return doc.get('services') or {}


def test_compose_files_exist():
    names = {os.path.basename(p) for p in COMPOSE_FILES}
    assert 'compose.yaml' in names, names


@pytest.mark.parametrize('path', COMPOSE_FILES,
                         ids=[os.path.basename(p) for p in COMPOSE_FILES])
def test_no_trapper_service(path):
    for name, service in _services(path).items():
        service = service or {}
        build = service.get('build')
        context = build.get('context', '') if isinstance(build, dict) \
            else (build or '')
        for value in (name, service.get('image', ''), context,
                      service.get('container_name', '')):
            assert not FORBIDDEN.search(str(value)), \
                '{}: service {} -> {}'.format(os.path.basename(path), name,
                                              value)


def test_no_trapper_in_registry_or_dockerfiles():
    paths = [os.path.join(REPO, 'apps', 'registry.yaml'),
             os.path.join(REPO, 'deploy', 'caddy', 'Caddyfile')]
    paths += glob.glob(os.path.join(REPO, 'apps', 'generated', '*'))
    paths += glob.glob(os.path.join(REPO, '**', 'Dockerfile'),
                       recursive=True)
    paths += glob.glob(os.path.join(REPO, 'ckan', 'requirements*.txt'))
    offenders = []
    for path in paths:
        if not os.path.isfile(path) or '/.git/' in path:
            continue
        with open(path, encoding='utf-8', errors='replace') as handle:
            for number, line in enumerate(handle, start=1):
                stripped = line.strip()
                if stripped.startswith('#'):
                    continue  # comments may explain the decision
                if FORBIDDEN.search(stripped):
                    offenders.append('{}:{}: {}'.format(
                        os.path.relpath(path, REPO), number, stripped))
    assert not offenders, '\n'.join(offenders)


@pytest.mark.portal
def test_no_trapper_app_in_gallery(portal):
    assert base_url()
    page = portal.get(ANONYMOUS, '/apps')
    assert page.status_code == 200
    links = re.findall(r'href="([^"]+)"', page.text)
    assert not [link for link in links if FORBIDDEN.search(link)]
