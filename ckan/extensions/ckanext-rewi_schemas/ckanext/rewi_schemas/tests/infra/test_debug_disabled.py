"""CKAN never runs with debug = true, not even in the dev image (infra).

With ``debug = true`` CKAN loads Flask-DebugToolbar, and its config panel
renders the whole Flask app.config -- SECRET_KEY (which signs sessions, CSRF
tokens and API-token JWTs), the JWT secrets and every database URL with its
password -- into every HTML page, anonymously. ckan-dev's start script forces
``[DEFAULT] debug = true`` before /docker-entrypoint.d runs, so these tests
replay that start sequence against a copy of the image's ckan.ini.

They need the image's entrypoint script and the ``ckan`` CLI, so they run in
the ckan-dev container (`make test`), never against the portal's own files.
"""
import configparser
import os
import shutil
import subprocess

import pytest

ENTRYPOINT = '/docker-entrypoint.d/10-rewi-config.sh'
DEV_START = '/srv/app/start_ckan_development.sh'
IMAGE_INI = os.environ.get('CKAN_INI', '/srv/app/ckan.ini')

pytestmark = pytest.mark.skipif(
    not (os.path.exists(ENTRYPOINT) and os.path.exists(IMAGE_INI)
         and shutil.which('ckan')),
    reason='needs the rewi/ckan image (entrypoint script and ckan CLI)')


def _effective(ini_path, key):
    """The value CKAN reads: [app:main] first, then [DEFAULT]."""
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str
    parser.read(ini_path)
    return parser.get('app:main', key, fallback=None)


def _truthy(value):
    return str(value).strip().lower() in ('true', 'yes', 'on', '1')


@pytest.fixture
def ini_copy(tmp_path):
    path = tmp_path / 'ckan.ini'
    shutil.copy(IMAGE_INI, path)
    return path


def _run_entrypoint(ini_path, extra_dir):
    env = dict(os.environ, CKAN_INI=str(ini_path), REWI_BUILD_TIME='true',
               REWI_EXTRA_INI_DIR=str(extra_dir))
    return subprocess.run(['bash', ENTRYPOINT], env=env, capture_output=True,
                          text=True, timeout=600)


def _overlay(tmp_path, text=None):
    """The dev overlay directory: deploy/config/dev when mounted, else empty."""
    overlay = tmp_path / 'overlay'
    source = '/srv/app/config/ckan.ini.local.d'
    if os.path.isdir(source):
        shutil.copytree(source, overlay)
    else:
        overlay.mkdir()
    if text is not None:
        (overlay / '99-test.ini').write_text(text)
    return overlay


def test_dev_start_sequence_ends_with_debug_off(ini_copy, tmp_path):
    # What ckan-dev's start_ckan_development.sh does before our entrypoint.
    subprocess.run(['ckan', 'config-tool', str(ini_copy), '-s', 'DEFAULT',
                    'debug = true'], check=True, capture_output=True,
                   timeout=120)
    result = _run_entrypoint(ini_copy, _overlay(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    debug = _effective(ini_copy, 'debug')
    assert debug is not None and not _truthy(debug), debug


def test_entrypoint_refuses_a_fragment_that_enables_debug(ini_copy, tmp_path):
    result = _run_entrypoint(
        ini_copy, _overlay(tmp_path, '[app:main]\ndebug = true\n'))
    assert result.returncode != 0, result.stdout
    assert 'debug' in result.stderr, result.stderr


def test_image_ini_has_debug_off():
    debug = _effective(IMAGE_INI, 'debug')
    assert debug is not None and not _truthy(debug), debug


@pytest.mark.skipif(not os.path.exists(DEV_START),
                    reason='not the ckan-dev image')
def test_dev_server_runs_without_the_werkzeug_debugger():
    with open(DEV_START, encoding='utf-8') as handle:
        script = handle.read()
    assert 'CKAN_OPTIONS="--disable-debugger"' in script, \
        'ckan run in the dev image still enables the Werkzeug debugger'
