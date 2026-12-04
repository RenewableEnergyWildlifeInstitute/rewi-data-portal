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


def css_rules(name):
    """``[(selector, body)]`` for every rule in a theme stylesheet, one
    entry per selector in a list, whitespace collapsed. Rules nested in
    @media come out as plain rules."""
    css = re.sub(r'/\*.*?\*/', '', read(ASSETS, 'css', name), flags=re.DOTALL)
    rules = []
    for selectors, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
        for selector in selectors.split(','):
            rules.append((' '.join(selector.split()), body))
    return rules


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


def test_layout_tokens_are_local_to_rewi_css():
    """The layout tokens belong to the portal's CSS, not to the
    /rewi/tokens.css contract that hosted apps link."""
    tokens = contrast.load_tokens()
    css = read(ASSETS, 'css', 'rewi.css')
    for name in ('--rewi-container-max', '--rewi-gutter',
                 '--rewi-nav-pad-x', '--rewi-header-scrim'):
        assert re.search(re.escape(name) + r'\s*:', css), name
        assert name not in tokens, name


def test_dropdowns_open_on_click_not_hover():
    """With JS, Explore and the account menu open on click only (rewi.js),
    so hover never disagrees with aria-expanded. Hover and focus-within
    open Explore only as the no-JS fallback. The account panel's no-JS
    fallback is focus-within alone: hover never opens it."""
    openers = [selector for selector, _body in css_rules('rewi.css')
               if re.search(r':(hover|focus-within)\b', selector)
               and re.search(r'\.(sub-menu|account-menu__panel)$', selector)]
    assert any(':hover' in s for s in openers), openers
    assert any(':focus-within' in s for s in openers), openers
    account = 'html:not(.rewi-js) .account-menu:focus-within > .account-menu__panel'
    assert account in openers, openers
    for selector in openers:
        if selector == account:
            continue
        assert 'account-menu' not in selector, selector
        assert selector.startswith(
            'html:not(.rewi-js) .nav-list__item--has-children'), selector


def test_buttons_keep_the_focus_ring():
    """CKAN's .btn:focus removes the outline; rewi.css puts the 3px
    --rewi-focus ring back on .btn:focus-visible."""
    assert any(
        selector == '.btn:focus-visible' and
        re.search(r'outline:\s*3px solid var\(--rewi-focus\)', body)
        for selector, body in css_rules('rewi.css'))


def test_desktop_bar_has_a_second_row_for_long_labels():
    """The desktop bar is one row that never wraps; when translated labels
    do not fit, rewi.js sets .site-header--wrap and the nav takes a second
    row instead of running "Log in" off the window."""
    rules = css_rules('rewi.css')

    def declares(selector, pattern):
        return any(s == selector and re.search(pattern, body)
                   for s, body in rules)
    assert declares('.nav-list', r'flex-wrap:\s*nowrap')
    assert declares('.site-header--wrap .nav-list', r'flex-wrap:\s*wrap')
    assert declares('.site-header--wrap .account-cta', r'flex-shrink:\s*0')
    js = read(ASSETS, 'js', 'rewi.js')
    assert "classList.toggle('site-header--wrap'" in js


def test_header_account_menu_markup():
    """The account dropdown keeps CKAN's block names (so plugins that
    extend them still land in it), logs out by POST with a CSRF token,
    and is a disclosure: a button and a list of links, no ARIA menu."""
    source = read(TEMPLATES, 'header.html')
    for block in ('header_account', 'header_account_container_content',
                  'header_account_logged', 'header_account_profile',
                  'header_dashboard', 'header_account_settings_link',
                  'header_account_log_out_link', 'header_account_notlogged'):
        assert re.search(r'\{%%-?\s*block %s\s' % block, source), block
    log_out = re.search(r'block header_account_log_out_link\s*%\}(.*?)'
                        r'\{%\s*endblock', source, flags=re.DOTALL).group(1)
    assert re.search(r'<form [^>]*method="post"', log_out)
    assert '{{ h.csrf_input() }}' in log_out
    assert "_('Logged in:')" in source
    for aria_menu in ('role="menu"', 'menuitem', 'aria-haspopup'):
        assert aria_menu not in source, aria_menu


@pytest.mark.parametrize('template', [
    'base.html', 'header.html', 'footer.html', 'home/index.html',
    'snippets/package_item.html', 'package/read.html',
    'package/resource_read.html',
    'ckanext_pages/page.html', 'user/login.html', 'user/logout.html',
    'user/snippets/login_form.html', 'user/edit.html', 'user/dashboard.html',
    'user/read_base.html', 'admin/base.html',
    'organization/confirm_delete.html', 'group/confirm_delete.html',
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
                     'header-account', 'header-cta', 'account-menu',
                     'account-menu-toggle']),
    ('footer.html', ['site-footer']),
    ('home/index.html', ['home-hero', 'home-search', 'home-stats',
                         'home-stats-more', 'home-browse',
                         'home-recent-more', 'home-contributors-all']),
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


def test_browse_tabs_strip_is_gone():
    """The per-type pages' tab strip was replaced by Browse (/search)."""
    assert '.rewi-browse-tabs' not in read(ASSETS, 'css', 'rewi.css')
    assert not os.path.exists(os.path.join(TEMPLATES, 'snippets',
                                           'rewi_browse_tabs.html'))
