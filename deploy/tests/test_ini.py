"""00-base.ini, the fragment merge helper and the image's plugin list.

The plugin line exists in three places that must agree: architecture.md
section 3 (the design), 00-base.ini (what CKAN loads) and the Dockerfile's
CKAN__PLUGINS (what ckan-base's prerun writes before the fragments are
applied, and what `ckan db init` sees on first boot).
"""
import configparser
import importlib.util
import re

import pytest
from conftest import DEPLOY, FRAGMENT_DIR, REPO, read_fragment

LIB = REPO / 'ckan' / 'docker-entrypoint.d' / 'lib'


def _load(name):
    spec = importlib.util.spec_from_file_location(name, LIB / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


flatten_ini = _load('flatten_ini')
check_declarations = _load('check_declarations')


def _architecture_plugins(text):
    block = re.search(r'```\n(ckan\.plugins = .*?)```', text, re.DOTALL).group(1)
    return block.split('=', 1)[1].split()


def _dockerfile_plugins():
    dockerfile = (REPO / 'ckan' / 'Dockerfile').read_text()
    return re.search(r'CKAN__PLUGINS="([^"]+)"', dockerfile).group(1).split()


def _base_plugins(base_ini):
    return base_ini.get('app:main', 'ckan.plugins').split()


def test_plugin_line_matches_architecture(base_ini, architecture):
    assert _base_plugins(base_ini) == _architecture_plugins(architecture)


def test_dockerfile_plugins_match_base_ini(base_ini):
    assert _dockerfile_plugins() == _base_plugins(base_ini)


def test_plugin_order_rules(base_ini):
    plugins = _base_plugins(base_ini)
    assert plugins[0] == 'rewi_theme'
    assert plugins.index('rewi_schemas') < plugins.index('validation')
    assert plugins.index('rewi_schemas') < plugins.index('scheming_datasets')
    assert len(plugins) == len(set(plugins))
    assert 'envvars' not in plugins
    assert 'rewi_seed' not in plugins  # dev/staging overlays only


@pytest.mark.parametrize('key,value', [
    ('ckan.site_url', '%(CKAN_SITE_URL)s'),
    ('ckan.storage_path', '/var/lib/ckan'),
    ('ckan.max_resource_size', '1024'),
    ('sqlalchemy.url', '%(CKAN_SQLALCHEMY_URL)s'),
    ('solr_url', '%(CKAN_SOLR_URL)s'),
    ('ckan.redis.url', '%(CKAN_REDIS_URL)s'),
    ('ckan.datastore.write_url', '%(CKAN_DATASTORE_RW_URL)s'),
    ('ckan.datastore.read_url', '%(CKAN_DATASTORE_RO_URL)s'),
    ('ckan.harvest.mq.type', 'redis'),
    ('ckan.harvest.mq.hostname', 'redis'),
    ('ckanext.spatial.search_backend', 'solr-bbox'),
    ('ckan.views.default_views', 'datatables_view'),
    ('ckanext.xloader.jobs_db.uri', '%(CKAN_SQLALCHEMY_URL)s'),
    ('rewi.warehouse.loader_url', '%(CKAN_REWI_WH_LOADER_URL)s'),
    ('rewi.warehouse.mart_url', '%(CKAN_REWI_WH_MART_URL)s'),
    ('rewi.warehouse.dossier_url', '%(CKAN_REWI_WH_DOSSIER_URL)s'),
])
def test_base_ini_keys(base_ini, key, value):
    assert base_ini.get('app:main', key) == value


def test_base_ini_has_no_scheming_or_secret_literals(base_ini):
    for key, value in base_ini.items('app:main', raw=True):
        assert not key.startswith('scheming.'), 'scheming keys belong to 10-packages.ini'
        if re.search(r'(password|secret|token)', key, re.IGNORECASE):
            assert value.startswith('%(CKAN_'), f'{key} must come from the environment'


def test_web_process_never_gets_analyst_credentials(compose):
    """Architecture 1.5: web processes never hold wh_analyst credentials."""
    for fragment in FRAGMENT_DIR.glob('*.ini'):
        parser = read_fragment(fragment)
        for section in parser.sections():
            for key, value in parser.items(section, raw=True):
                assert 'analyst' not in value.lower(), f'{fragment.name}: {key}'
    for name, value in compose['x-ckan-env'].items():
        assert 'analyst' not in f'{name}{value}'.lower()
        assert not re.search(r'postgresql://(postgres|wha_)', str(value)), name


def test_fragment_names_sort_lexically():
    names = sorted(p.name for p in FRAGMENT_DIR.glob('*.ini'))
    assert names[0] == '00-base.ini'
    for name in names:
        assert re.fullmatch(r'\d\d-[a-z0-9_-]+\.ini', name), name


@pytest.mark.parametrize('fragment', sorted(FRAGMENT_DIR.glob('*.ini')), ids=lambda p: p.name)
def test_every_fragment_flattens(fragment):
    """Each component's fragment must survive the entrypoint's merge step."""
    flat = flatten_ini.flatten(fragment.read_text())
    parsed = configparser.ConfigParser(interpolation=None)
    parsed.optionxform = str
    parsed.read_string(flat)
    original = read_fragment(fragment)
    for section in original.sections():
        assert set(dict(original.items(section, raw=True))) == set(dict(parsed.items(section, raw=True)))


class TestFlattenIni:
    def test_joins_continuation_lines(self):
        text = '[app:main]\nckan.plugins = a b\n    c d\n    e\n'
        assert 'ckan.plugins = a b c d e' in flatten_ini.flatten(text)

    def test_adds_section_header(self):
        out = flatten_ini.flatten('# comment\nfoo = bar\n')
        assert out.startswith('[app:main]\nfoo = bar')

    def test_keeps_placeholders_and_case(self):
        out = flatten_ini.flatten('[app:main]\nSECRET_KEY = %(CKAN_SECRET_KEY)s\n')
        assert 'SECRET_KEY = %(CKAN_SECRET_KEY)s' in out

    def test_rejects_duplicate_keys(self):
        with pytest.raises(flatten_ini.FragmentError):
            flatten_ini.flatten('[app:main]\na = 1\na = 2\n')

    def test_keeps_other_sections(self):
        out = flatten_ini.flatten('[app:main]\na = 1\n[logger_root]\nlevel = INFO\n')
        assert '[logger_root]\nlevel = INFO' in out

    def test_empty_value(self):
        out = flatten_ini.flatten('[app:main]\nckan.auth.roles_that_cascade_to_sub_groups =\n')
        assert 'ckan.auth.roles_that_cascade_to_sub_groups = ' in out

    def test_main_exit_status(self, tmp_path, capsys):
        bad = tmp_path / 'bad.ini'
        bad.write_text('[app:main]\na = 1\na = 2\n')
        assert flatten_ini.main(['flatten_ini.py', str(bad)]) == 2
        assert flatten_ini.main(['flatten_ini.py']) == 2
        good = tmp_path / 'good.ini'
        good.write_text('a = 1\n')
        assert flatten_ini.main(['flatten_ini.py', str(good)]) == 0
        assert '[app:main]' in capsys.readouterr().out


class TestCheckDeclarations:
    def test_has_declaration_variants(self, tmp_path):
        assert not check_declarations._has_declaration(tmp_path)
        (tmp_path / 'config_declaration_structured_data.yml').write_text('')
        assert check_declarations._has_declaration(tmp_path)

    def test_ignores_other_extensions(self, tmp_path):
        (tmp_path / 'config_declaration.txt').write_text('')
        assert not check_declarations._has_declaration(tmp_path)

    def test_missing_directory(self, tmp_path):
        assert not check_declarations._has_declaration(tmp_path / 'nope')

    def test_extension_root_requires_ckanext(self):
        assert check_declarations._extension_root('json.decoder') is None


@pytest.mark.parametrize('overlay', ['dev/90-dev.ini', 'staging/90-staging.ini'])
def test_seed_overlays_enable_both_switches(overlay):
    """`make seed` needs the rewi_seed plugin AND rewi.seed.enabled = true;
    only the dev and staging overlays set them (never the image)."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(DEPLOY / 'config' / overlay)
    assert 'rewi_seed' in parser.get('app:main', 'ckan.plugins').split()
    assert parser.get('app:main', 'rewi.seed.enabled') == 'true'


def test_seed_not_enabled_by_image_fragments():
    for fragment in FRAGMENT_DIR.glob('*.ini'):
        assert 'rewi.seed.enabled' not in fragment.read_text(), fragment.name
