# encoding: utf-8
"""Gallery card building and audience filtering. Pure Python."""
import pytest

from ckanext.rewi_schemas.apps import auth, gallery


@pytest.mark.parametrize('docs,url', [
    ('docs/user/simulation.md', '/docs/user/simulation/'),
    ('docs/user/index.md', '/docs/user/'),
    ('docs/index.md', '/docs/'),
    ('https://example.org/guide', 'https://example.org/guide'),
    ('docs/../../etc/passwd.md', None),
    ('', None),
])
def test_docs_url(docs, url):
    assert gallery.docs_url(docs) == url


def test_thumbnail_url():
    assert gallery.thumbnail_url('solar-camtrap-sim.svg') == \
        '/rewi-apps/thumbnails/solar-camtrap-sim.svg'
    assert gallery.thumbnail_url('https://x.org/a.png') == 'https://x.org/a.png'
    assert gallery.thumbnail_url('missing.png') == gallery.PLACEHOLDER_THUMBNAIL
    assert gallery.thumbnail_url('../plugin.py') == gallery.PLACEHOLDER_THUMBNAIL


def test_container_card():
    card = gallery.container_card({
        'slug': 'demo', 'title': 'Demo', 'description': 'd',
        'audience': 'logged_in', 'thumbnail': 'nope.png',
        'docs': 'docs/user/demo.md', 'icon': 'map'})
    assert card['url'] == '/apps/demo/'
    assert card['kind'] == 'container'
    assert card['docs_url'] == '/docs/user/demo/'


class _Plugin(object):
    def __init__(self, entries):
        self.entries = entries

    def rewi_insights(self):
        if isinstance(self.entries, Exception):
            raise self.entries
        return self.entries


def _url_for(endpoint):
    if endpoint == 'missing.view':
        raise LookupError(endpoint)
    return '/' + endpoint.replace('.', '/')


def test_insight_cards_normalise_skip_and_dedupe():
    providers = [
        ('one', _Plugin([
            {'slug': 'coverage', 'title': 'Coverage', 'blueprint': 'ins.coverage'},
            {'slug': 'explore', 'title': 'Explore', 'endpoint': 'ins.explore',
             'access': 'logged_in', 'icon': 'compass', 'description': 'x'},
            {'slug': 'bad-access', 'title': 'B', 'blueprint': 'ins.b',
             'access': 'admins'},
            {'slug': 'no-title', 'blueprint': 'ins.c'},
            {'slug': 'gone', 'title': 'Gone', 'blueprint': 'missing.view'},
            'not a dict',
        ])),
        ('two', _Plugin([
            {'slug': 'coverage', 'title': 'Dup', 'blueprint': 'other.coverage'},
        ])),
        ('broken', _Plugin(RuntimeError('boom'))),
    ]
    cards = gallery.insight_cards(providers, _url_for)
    assert [c['slug'] for c in cards] == ['coverage', 'explore']
    assert cards[0]['audience'] == 'public'
    assert cards[0]['url'] == '/ins/coverage'
    assert cards[0]['title'] == 'Coverage'
    assert cards[1]['audience'] == 'logged_in'
    assert cards[1]['icon'] == 'compass'


def test_visible_filters_by_audience():
    cards = [{'slug': a, 'audience': a}
             for a in ('public', 'logged_in', 'org_member')]
    shown, hidden = gallery.visible(cards, auth.ANONYMOUS)
    assert [c['slug'] for c in shown] == ['public'] and hidden == 2

    user = auth.Requester(True, 'u', 'n', False, lambda: False)
    shown, hidden = gallery.visible(cards, user)
    assert [c['slug'] for c in shown] == ['public', 'logged_in'] and hidden == 1

    member = auth.Requester(True, 'u', 'n', False, lambda: True)
    assert gallery.visible(cards, member)[1] == 0


def test_insight_with_explicit_url_and_unsafe_urls():
    providers = [('p', _Plugin([
        {'slug': 'guide', 'title': 'Guide', 'url': '/docs/user/'},
        {'slug': 'ext', 'title': 'Ext', 'url': 'https://example.org/x'},
        {'slug': 'both', 'title': 'Both', 'url': '/ignored',
         'blueprint': 'ins.both'},
        {'slug': 'proto-rel', 'title': 'Evil', 'url': '//evil.example/'},
        {'slug': 'js', 'title': 'Evil', 'url': 'javascript:alert(1)'},
    ]))]
    cards = {c['slug']: c for c in gallery.insight_cards(providers, _url_for)}
    assert sorted(cards) == ['both', 'ext', 'guide']
    assert cards['guide']['url'] == '/docs/user/'
    assert cards['ext']['url'] == 'https://example.org/x'
    assert cards['both']['url'] == '/ins/both'
