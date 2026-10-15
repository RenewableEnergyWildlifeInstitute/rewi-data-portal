# encoding: utf-8
"""apps/tools/gen_caddy.py: golden file, determinism, --check and rejection.

Pure Python. The generator is loaded by file path from the monorepo, so these
tests skip when the extension is installed outside the repo.
"""
import importlib.util
import os

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, 'fixtures')
REPO_ROOT = os.path.normpath(os.path.join(HERE, *(['..'] * 7)))
GEN_CADDY = os.path.join(REPO_ROOT, 'apps', 'tools', 'gen_caddy.py')

pytestmark = pytest.mark.skipif(
    not os.path.isfile(GEN_CADDY), reason='not running inside the monorepo')


@pytest.fixture(scope='module')
def gen():
    spec = importlib.util.spec_from_file_location('gen_caddy', GEN_CADDY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path):
    with open(path) as f:
        return f.read()


def test_golden_file(gen, tmp_path):
    """Regenerate the golden with:
    python3 apps/tools/gen_caddy.py --registry <fixtures>/registry.yaml
        --output <fixtures>/apps.caddy.golden
    and review the diff by hand -- it is the proxy's security boundary.
    """
    out = tmp_path / 'apps.caddy'
    assert gen.main(['--registry', os.path.join(FIXTURES, 'registry.yaml'),
                     '--output', str(out)]) == 0
    assert out.read_text() == _read(os.path.join(FIXTURES, 'apps.caddy.golden'))


def test_output_is_deterministic_and_order_independent(gen):
    registry = gen.load_registry_module()
    apps = registry.load_strict(os.path.join(FIXTURES, 'registry.yaml'))
    assert gen.render(apps) == gen.render(list(reversed(apps)))


def test_golden_semantics(gen):
    text = _read(os.path.join(FIXTURES, 'apps.caddy.golden'))
    # Disabled apps are not routed.
    assert 'handle_path /apps/retired/' not in text
    # Public apps get no forward_auth; the others do, with their own slug.
    open_block = text.split('handle_path /apps/open-map/*')[1].split('\n}\n')[0]
    assert 'forward_auth ' not in open_block.replace('no forward_auth.', '')
    for slug in ('members-only', 'registered'):
        block = text.split('handle_path /apps/{}/*'.format(slug))[1].split('\n}\n')[0]
        assert 'forward_auth ckan:5000' in block
        assert 'uri /rewi/app-auth/{}'.format(slug) in block
        assert ('copy_headers X-Rewi-User-Id X-Rewi-User-Name X-Rewi-Sysadmin'
                in block)
        assert 'redir * /user/login?came_from=/apps/{}/ 302'.format(slug) in block
        # Client identity headers are stripped before forward_auth runs.
        assert block.index('request_header -X-Rewi-*') < block.index('forward_auth')


def test_repo_generated_file_is_up_to_date(gen):
    """The same check CI runs: registry.yaml and apps.caddy agree."""
    assert gen.main(['--check']) == 0


def test_check_detects_stale_output(gen, tmp_path):
    out = tmp_path / 'apps.caddy'
    out.write_text('# stale\n')
    assert gen.main(['--registry', os.path.join(FIXTURES, 'registry.yaml'),
                     '--output', str(out), '--check']) == 1
    assert out.read_text() == '# stale\n', '--check must not write'


def test_invalid_registry_fails_without_writing(gen, tmp_path, capsys):
    registry = tmp_path / 'registry.yaml'
    registry.write_text(yaml.safe_dump([{
        'slug': 'evil', 'title': 'Evil', 'description': 'x',
        'upstream': 'app:1 {\n}\nrespond 200', 'audience': 'public',
        'db_role': 'none', 'thumbnail': 'x.png', 'healthcheck': '/healthz',
        'docs': 'docs/x.md'}]))
    out = tmp_path / 'apps.caddy'
    assert gen.main(['--registry', str(registry), '--output', str(out)]) == 2
    assert not out.exists()
    assert 'upstream' in capsys.readouterr().err


def test_empty_registry(gen):
    text = gen.render([])
    assert 'No enabled apps' in text
    assert 'handle_path' not in text
