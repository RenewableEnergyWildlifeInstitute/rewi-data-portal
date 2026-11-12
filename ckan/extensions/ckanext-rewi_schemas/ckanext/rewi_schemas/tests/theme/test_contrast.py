"""WCAG contrast of the shipped tokens (architecture.md section 11).

Ratios are recomputed from tokens.css, so changing a colour that breaks a
documented accessibility claim fails here.
"""
import pytest

from ckanext.rewi_schemas.theme import contrast

AA_TEXT = 4.5
AA_LARGE_TEXT = 3.0
AAA_TEXT = 7.0
#: WCAG 1.4.11 non-text contrast, which a focus ring must meet.
AA_NON_TEXT = 3.0


@pytest.fixture(scope='module')
def tokens():
    return contrast.load_tokens()


def ratio(tokens, fg, bg):
    return contrast.contrast_ratio(tokens[fg], tokens[bg])


def test_every_section_11_token_is_declared(tokens):
    expected = {
        '--rewi-navy': '#33394c',
        '--rewi-navy-text': '#32394e',
        '--rewi-navy-deep': '#394153',
        '--rewi-orange': '#dd7527',
        '--rewi-orange-text': '#a95510',
        '--rewi-slate': '#5c6f7c',
        '--rewi-slate-logo': '#435664',
        '--rewi-slate-alt': '#425563',
        '--rewi-off-white': '#f7f8f8',
        '--rewi-panel-light': '#e7eaeb',
        '--rewi-border': '#adb7bd',
        '--rewi-divider': '#d6dbde',
        '--rewi-focus': '#1565c0',
        '--rewi-hero-overlay': 'rgba(13,56,101,.4)',
        '--rewi-radius': '0',
        '--rewi-shadow-card': '0 2px 7px 3px rgba(92,111,124,.15)',
        '--rewi-weight-light': '300',
        '--rewi-weight-bold': '700',
    }
    for name, value in expected.items():
        assert tokens.get(name) == value, name


def test_orange_text_passes_aa_on_white_and_off_white(tokens):
    assert ratio(tokens, '--rewi-orange-text', '--rewi-white') >= AA_TEXT
    assert ratio(tokens, '--rewi-orange-text', '--rewi-off-white') >= AA_TEXT


def test_documented_orange_text_ratios(tokens):
    assert ratio(tokens, '--rewi-orange-text', '--rewi-white') == \
        pytest.approx(5.26, abs=0.01)
    assert ratio(tokens, '--rewi-orange-text', '--rewi-off-white') == \
        pytest.approx(4.94, abs=0.01)


def test_navy_passes_aaa(tokens):
    for name in ('--rewi-navy', '--rewi-navy-text'):
        assert ratio(tokens, name, '--rewi-white') >= AAA_TEXT, name
    assert ratio(tokens, '--rewi-navy', '--rewi-white') == \
        pytest.approx(11.5, abs=0.05)


def test_primary_button_is_large_text_only(tokens):
    """White on #dd7527 passes only as large text (rewi.css sizes it)."""
    r = ratio(tokens, '--rewi-white', '--rewi-orange')
    assert AA_LARGE_TEXT <= r < AA_TEXT
    # 18.66px expressed in rem at the 16px root.
    assert float(tokens['--rewi-large-text'].rstrip('rem')) * 16 >= 18.66


def test_small_button_fill_passes_aa(tokens):
    assert ratio(tokens, '--rewi-white', '--rewi-orange-text') >= AA_TEXT


def test_navy_on_orange_is_not_used_for_text(tokens):
    """The rejected earlier idea: 3.63:1 fails AA for normal text."""
    assert ratio(tokens, '--rewi-navy', '--rewi-orange') < AA_TEXT


@pytest.mark.parametrize('fg, bg', [
    # Badge and band combinations used in rewi.css.
    ('--rewi-white', '--rewi-navy'),
    ('--rewi-white', '--rewi-navy-deep'),
    ('--rewi-white', '--rewi-slate-alt'),
    ('--rewi-navy-text', '--rewi-panel-light'),
    ('--rewi-navy-text', '--rewi-off-white'),
    ('--rewi-focus', '--rewi-white'),
    ('--rewi-slate', '--rewi-white'),
])
def test_ui_combinations_pass_aa(tokens, fg, bg):
    assert ratio(tokens, fg, bg) >= AA_TEXT


@pytest.mark.parametrize('bg', ['--rewi-navy', '--rewi-navy-deep'])
def test_focus_ring_is_white_on_navy(tokens, bg):
    """The --rewi-focus blue fails 1.4.11 on the navy dropdowns and footer
    bands, which is why rewi.css rings focus in white there."""
    assert ratio(tokens, '--rewi-focus', bg) < AA_NON_TEXT
    assert ratio(tokens, '--rewi-white', bg) >= AA_NON_TEXT


def test_parse_tokens_ignores_comments_and_later_root_blocks():
    css = """
    /* :root { --x: #000; } */
    :root { --a: #fff; --b: 0 1px 2px rgba(0,0,0,.1); }
    :root { --a: #000; }
    """
    assert contrast.parse_tokens(css) == {
        '--a': '#fff', '--b': '0 1px 2px rgba(0,0,0,.1)'}


@pytest.mark.parametrize('value, rgb', [
    ('#fff', (255, 255, 255)),
    ('#A95510', (169, 85, 16)),
])
def test_hex_to_rgb(value, rgb):
    assert contrast.hex_to_rgb(value) == rgb


def test_hex_to_rgb_rejects_non_hex():
    with pytest.raises(ValueError):
        contrast.hex_to_rgb('rgba(0,0,0,1)')


def test_ratio_extremes():
    assert contrast.contrast_ratio('#000000', '#ffffff') == \
        pytest.approx(21.0)
    assert contrast.contrast_ratio('#777777', '#777777') == \
        pytest.approx(1.0)


def _status_rules():
    """``{selector: (background, color)}`` for the validation badge
    overrides in rewi.css."""
    import os
    import re
    path = os.path.join(os.path.dirname(contrast.TOKENS_CSS), 'rewi.css')
    with open(path, encoding='utf-8') as fh:
        css = re.sub(r'/\*.*?\*/', '', fh.read(), flags=re.DOTALL)
    rules = {}
    for selectors, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
        bg = re.search(r'background-color:\s*(#[0-9a-fA-F]{6})', body)
        fg = re.search(r'(?<!-)color:\s*(#[0-9a-fA-F]{6})', body)
        for selector in selectors.split(','):
            selector = ' '.join(selector.split())
            if '.status.' in selector and bg and fg:
                rules[selector] = (bg.group(1), fg.group(1))
    return rules


@pytest.mark.parametrize('state', ['success', 'failure', 'invalid', 'error',
                                   'unknown', 'created', 'running',
                                   'pending'])
def test_validation_badge_states_pass_aa(state):
    """ckanext-validation's badge (white on #97ca00 = 1.95:1 upstream) is
    overridden for every state with an AA fill."""
    rules = _status_rules()
    bg, fg = rules['body .status.{}'.format(state)]
    assert contrast.contrast_ratio(fg, bg) >= AA_TEXT


# Region surfaces (rewi.css "Region surfaces"): white cards on a grey
# canvas, outlined by --rewi-edge-region.

def test_region_outline_meets_non_text_contrast_on_cards(tokens):
    """WCAG 1.4.11: a card's outline is what separates it from the canvas
    when shadows are lost (High Contrast mode, poor screens)."""
    assert ratio(tokens, '--rewi-edge-region', '--rewi-surface-card') >= \
        AA_NON_TEXT


def test_region_surfaces_step_in_lightness(tokens):
    """The canvas is darker than the sunken strips, which are darker than
    the cards: a lightness ladder, so no region relies on hue."""
    luminance = contrast.relative_luminance
    page, sunken, card = (
        luminance(tokens[name]) for name in (
            '--rewi-surface-page', '--rewi-surface-sunken',
            '--rewi-surface-card'))
    assert page < sunken < card


@pytest.mark.parametrize('surface', [
    '--rewi-surface-page', '--rewi-surface-sunken', '--rewi-surface-card',
    '--rewi-surface-chrome'])
@pytest.mark.parametrize('text', [
    '--rewi-navy-text', '--rewi-orange-text', '--rewi-slate'])
def test_text_passes_aa_on_every_region_surface(tokens, text, surface):
    assert ratio(tokens, text, surface) >= AA_TEXT, (text, surface)
