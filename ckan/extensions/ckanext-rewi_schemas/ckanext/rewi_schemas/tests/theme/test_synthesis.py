"""Synthesis topic filtering and validation (theme/synthesis.py; pure)."""
import pytest
from ckan.plugins import toolkit

from ckanext.rewi_schemas.theme import nav, synthesis

POSTS = [
    {'name': 'a', 'page_type': 'blog', 'rewi_topic': 'wind-and-wildlife'},
    {'name': 'b', 'page_type': 'blog', 'rewi_topic': 'solar-and-biodiversity'},
    {'name': 'c', 'page_type': 'blog'},
    {'name': 'd', 'page_type': 'page', 'rewi_topic': 'wind-and-wildlife'},
    {'name': 'e', 'page_type': 'blog', 'rewi_topic': 'wind-and-wildlife'},
]


def test_filter_posts_keeps_order_and_only_blog_posts():
    assert [p['name'] for p in synthesis.filter_posts(
        POSTS, 'wind-and-wildlife')] == ['a', 'e']
    assert [p['name'] for p in synthesis.filter_posts(
        POSTS, 'wind-and-wildlife', limit=1)] == ['a']


@pytest.mark.ckan_config('rewi.theme.synthesis_topics', 'wind-and-wildlife')
def test_topic_validator_accepts_empty_and_configured_topics():
    assert synthesis.topic_validator('') == ''
    assert synthesis.topic_validator('wind-and-wildlife') == \
        'wind-and-wildlife'
    with pytest.raises(toolkit.Invalid):
        synthesis.topic_validator('solar-and-biodiversity')


def test_nav_synthesis_dropdown():
    topics = [{'name': 'wind-and-wildlife', 'title': 'Wind and Wildlife',
               'url': '/pages/wind-and-wildlife'}]
    items = nav.build_nav_items(lambda t: t, synthesis=topics,
                                current_path='/pages/wind-and-wildlife')
    assert [i['key'] for i in items] == [
        'search', 'explore', 'synthesis', 'about', 'contribute']
    syn = items[2]
    assert [(c['label'], c['url']) for c in syn['children']] == [
        ('Wind and Wildlife', '/pages/wind-and-wildlife'),
        ('All articles', '/blog')]
    assert syn['active'] is True
    # With no topic pages the dropdown still offers all posts.
    bare = nav.build_nav_items(lambda t: t)[2]
    assert [c['url'] for c in bare['children']] == ['/blog']
