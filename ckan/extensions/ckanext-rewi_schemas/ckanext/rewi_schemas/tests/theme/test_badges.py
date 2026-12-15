"""Badges: labels, escaping and the R9 unvalidated rule.

Pure-python: needs only markupsafe, so it runs without a CKAN app.
"""
import pytest
from markupsafe import Markup

from ckanext.rewi_schemas.theme import badges


@pytest.mark.parametrize('tier, label, modifier', [
    ('public', 'Public', 'public'),
    ('meta_only', 'Restricted Access', 'meta-only'),
    ('private', 'Private', 'private'),
    ('META_ONLY', 'Restricted Access', 'meta-only'),
    ('meta-only', 'Restricted Access', 'meta-only'),
    (' Public ', 'Public', 'public'),
])
def test_tier_badge_known_tiers(tier, label, modifier):
    html = badges.tier_badge(tier)
    assert isinstance(html, Markup)
    assert f'>{label}</span>' in html
    assert f'rewi-badge--tier-{modifier}' in html
    assert 'data-testid="badge-tier"' in html
    assert 'title="' in html


@pytest.mark.parametrize('tier', [None, '', 'secret', 42])
def test_tier_badge_unknown_is_empty(tier):
    assert badges.tier_badge(tier) == Markup('')


@pytest.mark.parametrize('dataset_type, label', [
    ('dataset', 'DATASET'),
    ('project', 'PROJECT'),
    ('paper', 'PAPER'),
    (None, 'DATASET'),
])
def test_type_badge_labels(dataset_type, label):
    html = badges.type_badge(dataset_type)
    assert f'>{label}</span>' in html
    assert 'data-testid="badge-type"' in html
    assert 'badge-validation' not in html


def test_unvalidated_package_type_forces_badge():
    # The status may not be indexed yet; the pseudo-type alone is enough.
    html = badges.type_badge('dataset', 'unvalidated', 'pending')
    assert '>UNVALIDATED</span>' in html
    assert 'VALIDATING' not in html


@pytest.mark.parametrize('status, label', [
    ('unvalidated', 'UNVALIDATED'),
    ('pending', 'VALIDATING'),
    ('failure', 'VALIDATION FAILED'),
])
def test_validation_status_badges(status, label):
    html = badges.type_badge('dataset', 'camera_trap', status)
    assert f'>{label}</span>' in html
    assert 'data-testid="badge-validation"' in html


def test_success_gets_a_green_validated_badge():
    html = badges.type_badge('dataset', 'camera_trap', 'success')
    assert 'rewi-badge--validation-success' in html
    assert '>VALIDATED</span>' in html


def test_validated_badge_passes_aa():
    from ckanext.rewi_schemas.theme import contrast
    assert contrast.contrast_ratio('#ffffff', '#2e7d32') >= 4.5


def test_projects_and_papers_never_get_validation_badges():
    for dataset_type in ('project', 'paper'):
        html = badges.type_badge(dataset_type, 'unvalidated', 'failure')
        assert 'badge-validation' not in html


def test_unknown_type_renders_no_type_badge_but_is_markup():
    html = badges.type_badge('harvest')
    assert html == Markup('')


def test_translation_hook_is_applied_and_escaped():
    html = badges.tier_badge('public', translate=lambda s: '<b>' + s)
    assert '<b>' not in html
    assert '&lt;b&gt;Public' in html


def test_every_table_entry_has_css():
    """Each badge modifier must be styled, or it renders as plain text."""
    import os
    css_path = os.path.join(os.path.dirname(badges.__file__),
                            'assets', 'css', 'rewi.css')
    with open(css_path, encoding='utf-8') as css_file:
        css = css_file.read()
    for kind, table in (('tier', badges.TIER_BADGES),
                        ('type', badges.TYPE_BADGES),
                        ('validation', badges.VALIDATION_BADGES)):
        for _label, modifier in table.values():
            selector = f'.rewi-badge--{kind}-{modifier}'
            assert selector in css, selector


def test_tier_labels_are_shown_as_written():
    """Public / Restricted Access / Private, not upper-cased by the
    stylesheet that upper-cases the other badges (client decision
    2026-12-14)."""
    import os
    import re
    css_path = os.path.join(os.path.dirname(badges.__file__),
                            'assets', 'css', 'rewi.css')
    with open(css_path, encoding='utf-8') as css_file:
        css = css_file.read()
    rule = re.search(r'\.rewi-badge--tier\s*\{([^}]*)\}', css)
    assert rule, '.rewi-badge--tier rule missing'
    assert re.search(r'text-transform:\s*none', rule.group(1))
    assert [label for label, _ in badges.TIER_BADGES.values()] == \
        ['Public', 'Restricted Access', 'Private']


def test_embargo_badge():
    """architecture.md 6.7: "Embargoed until <date>" while in force."""
    import datetime
    from ckanext.rewi_schemas.access import embargo
    later = (embargo.today_utc() + datetime.timedelta(days=9)).isoformat()
    html = badges.embargo_badge(later)
    assert isinstance(html, Markup)
    assert '>Embargoed until {}</span>'.format(later) in html
    assert 'data-testid="badge-embargo"' in html
    assert badges.embargo_badge(embargo.today_utc().isoformat()) == Markup('')
    assert badges.embargo_badge(None) == Markup('')
    assert badges.embargo_badge('<script>') == Markup('')
