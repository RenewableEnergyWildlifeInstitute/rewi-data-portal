"""Shared fixtures for the infrastructure tests (``make test-infra``).

These tests need no Docker and no CKAN: they read the compose files, the
ckan.ini fragments, the scripts and docs/architecture.md as data and check
that they agree with each other. Drift between those files is the usual way a
compose stack breaks (a placeholder nobody passes, a memory limit that no
longer matches the cost model, a cron line that lost a job), and every one of
those failures would otherwise only show up on a server.

Tests that do need Docker live in test_docker_integration.py and are skipped
unless ``REWI_DOCKER_TESTS=1``.
"""
import configparser
import pathlib
import re

import pytest
import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
DEPLOY = REPO / 'deploy'
FRAGMENT_DIR = REPO / 'ckan' / 'config' / 'ckan.ini.d'
ARCHITECTURE = REPO / 'docs' / 'architecture.md'

# Services that run in a plain `docker compose up` (no profile).
DEFAULT_SERVICES = {
    'proxy', 'ckan', 'ckan-worker', 'ckan-worker-evidence', 'ckan-cron',
    'harvest-gather', 'harvest-fetch', 'solr', 'redis', 'db', 'app-solar-sim',
}
# Every service built from the one rewi/ckan image.
CKAN_SERVICES = {
    'ckan', 'ckan-worker', 'ckan-worker-evidence', 'ckan-cron',
    'harvest-gather', 'harvest-fetch',
}


def load_yaml(path):
    with open(path, encoding='utf-8') as handle:
        return yaml.safe_load(handle)


def parse_memory(value):
    """Compose memory string ('1536M', '4G', '64M') -> bytes."""
    match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([KMG]?)B?', str(value).strip(), re.IGNORECASE)
    if not match:
        raise ValueError(f'unparseable memory value {value!r}')
    number, unit = float(match.group(1)), match.group(2).upper()
    return int(number * {'': 1, 'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3}[unit])


def read_fragment(path):
    """A ckan.ini fragment as a ConfigParser with keys and %(..)s kept raw."""
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str
    parser.read(path, encoding='utf-8')
    return parser


@pytest.fixture(scope='session')
def compose():
    return load_yaml(DEPLOY / 'compose.yaml')


@pytest.fixture(scope='session')
def compose_dev():
    return load_yaml(DEPLOY / 'compose.dev.yaml')


@pytest.fixture(scope='session')
def services(compose):
    return compose['services']


@pytest.fixture(scope='session')
def architecture():
    return ARCHITECTURE.read_text(encoding='utf-8')


@pytest.fixture(scope='session')
def base_ini():
    return read_fragment(FRAGMENT_DIR / '00-base.ini')
