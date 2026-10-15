"""Static asset integrity: token copy, fonts, webassets bundle, templates."""
import os
import re

import pytest
import yaml

from ckanext.rewi_schemas.theme import contrast

THEME_DIR = os.path.dirname(contrast.__file__)
ASSETS = os.path.join(THEME_DIR, 'assets')
PUBLIC = os.path.join(THEME_DIR, 'public')
TEMPLATES = os.path.join(THEME_DIR, 'templates')


def read(*parts, mode='r'):
    kwargs = {} if 'b' in mode else {'encoding': 'utf-8'}
    with open(os.path.join(*parts), mode, **kwargs) as handle:
        return handle.read()


def test_public_tokens_is_identical_copy():
    """/rewi/tokens.css (app contract) must match the bundled tokens."""
    assert read(ASSETS, 'css', 'tokens.css', mode='rb') == \
        read(PUBLIC, 'rewi', 'tokens.css', mode='rb')


def test_font_faces_point_at_shipped_woff2_files():
    css = read(ASSETS, 'css', 'tokens.css')
    urls = re.findall(r'url\("/fonts/([^"]+)"\)', css)
    assert len(urls) == 4
    for name in urls:
        path = os.path.join(PUBLIC, 'fonts', name)
        assert os.path.isfile(path), name
        assert read(path, mode='rb')[:4] == b'wOF2', name


def test_font_licence_is_shipped():
    licence = read(PUBLIC, 'fonts', 'LICENSE')
    assert 'SIL Open Font License' in licence
    assert 'Barlow' in licence


def test_webassets_bundles_reference_existing_files():
    bundles = yaml.safe_load(read(ASSETS, 'webassets.yml'))
    assert set(bundles) == {'main-css', 'main-js'}
    for bundle in bundles.values():
        for item in bundle['contents']:
            assert os.path.isfile(os.path.join(ASSETS, item)), item
    assert bundles['main-css']['contents'][0] == 'css/tokens.css'


def test_bootstrap_mapping_in_rewi_css():
    css = read(ASSETS, 'css', 'rewi.css')
    for declaration in ('--bs-primary: #dd7527',
                        '--bs-body-color: #32394e',
                        '--bs-link-color: #a95510',
                        '--bs-border-radius: 0',
                        '--bs-body-font-family: var(--rewi-font)'):
        assert declaration in css, declaration


def test_css_braces_balance():
    for name in ('tokens.css', 'rewi.css'):
        css = re.sub(r'/\*.*?\*/', '', read(ASSETS, 'css', name), flags=re.DOTALL)
        assert css.count('{') == css.count('}'), name


def test_rewi_css_uses_only_declared_tokens():
    tokens = contrast.load_tokens()
    css = read(ASSETS, 'css', 'rewi.css')
    local = set(re.findall(r'(--rewi-[a-z0-9-]+)\s*:', css))
    for name in set(re.findall(r'var\((--rewi-[a-z0-9-]+)', css)):
        assert name in tokens or name in local, name


@pytest.mark.parametrize('template', [
    'base.html', 'header.html', 'footer.html', 'home/index.html',
    'snippets/package_item.html', 'package/read.html',
])
def test_overrides_extend_rather_than_replace(template):
    """Every override must chain to the next template (plugin order)."""
    assert read(TEMPLATES, template).lstrip().startswith('{% ckan_extends %}')


def test_access_owned_templates_are_not_overridden():
    for name in ('members.html', 'member_new.html'):
        assert not os.path.exists(
            os.path.join(TEMPLATES, 'organization', name))


@pytest.mark.parametrize('template, testids', [
    ('header.html', ['site-header', 'site-search', 'site-nav',
                     'header-account', 'header-cta']),
    ('footer.html', ['site-footer']),
    ('home/index.html', ['home-hero', 'home-search', 'home-stats']),
    ('snippets/package_item.html', ['card-badges']),
    ('package/read.html', ['page-badges']),
])
def test_e2e_hooks_present(template, testids):
    source = read(TEMPLATES, template)
    for testid in testids:
        assert f'data-testid="{testid}"' in source, testid


def test_ini_fragment_sets_required_keys():
    import configparser
    ini_path = os.path.normpath(os.path.join(
        THEME_DIR, '..', '..', '..', '..', '..', 'config', 'ckan.ini.d',
        '60-theme.ini'))
    if not os.path.isfile(ini_path):
        pytest.skip('ini fragments are not shipped inside the package')
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(ini_path)
    section = parser['app:main']
    assert section['ckan.site_title']
    assert section['ckan.site_logo'].endswith('rewi-logo.svg')
    assert section['rewi.theme.typekit_enabled'] == 'false'
