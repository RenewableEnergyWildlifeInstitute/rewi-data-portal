# encoding: utf-8
"""Catalog paging URIs are encoded (dcat/paging.py).

ckanext-dcat 2.4.4 pastes q/fq into the hydra paging URIs unencoded, so a
query with a space made /catalog.ttl answer 500 to everyone. The first
tests are plain Python; the last one needs the CKAN test stack.
"""
import pytest

from ckanext.rewi_schemas.dcat import paging

BASE = 'https://data.rewi.test/catalog.ttl'


def test_rebuild_encodes_spaces_plus_and_ampersands():
    uri = BASE + '?q=a&b&fq=name:(a OR b) +x&page=2'
    args = [('q', 'a&b'), ('fq', 'name:(a OR b) +x'), ('page', '1'),
            ('ignored', 'z')]
    assert paging.rebuild_uri(uri, args) == (
        BASE + '?q=a%26b&fq=name%3A%28a+OR+b%29+%2Bx&page=2')


def test_rebuild_without_carried_args():
    assert paging.rebuild_uri(BASE + '?page=3', []) == BASE + '?page=3'


def test_unexpected_shape_falls_back_to_character_encoding():
    assert paging.rebuild_uri(BASE + '?fq=a b', []) == BASE + '?fq=a%20b'
    assert paging.encode_uri('https://x.org/a"<b>') == \
        'https://x.org/a%22%3Cb%3E'
    assert paging.encode_uri(BASE + '?page=1') == BASE + '?page=1'


def test_encode_paging_touches_only_uri_keys():
    info = {'count': 3, 'items_per_page': 100,
            'current': BASE + '?fq=a b&page=1',
            'next': BASE + '?fq=a b&page=2', 'first': None}
    paging.encode_paging(info)
    assert info['next'] == BASE + '?fq=a%20b&page=2'
    # 'current' is the URI of the hydra:PagedCollection node itself.
    assert info['current'] == BASE + '?fq=a%20b&page=1'
    assert info['count'] == 3 and info['first'] is None


def test_install_is_idempotent():
    pytest.importorskip('ckanext.dcat.logic')
    from ckanext.dcat import logic
    assert paging.install()
    wrapped = logic._pagination_info
    assert paging.install()
    assert logic._pagination_info is wrapped


def _ckan_test(func):
    """Apply this folder's CKAN markers to one test of a mixed module."""
    from .conftest import ckan_markers
    for marker in reversed(ckan_markers()):
        func = marker(func)
    return func


@_ckan_test
@pytest.mark.ckan_config('ckanext.dcat.datasets_per_page', '1')
def test_catalog_with_a_space_in_fq_serialises(app, make_dataset):
    """/catalog.ttl with fq=name:(a OR b) is a 200, anonymously, and its
    paging links are valid IRIs."""
    from rdflib import Graph

    one = make_dataset(rewi_package_type='unvalidated', tier='public')
    two = make_dataset(rewi_package_type='unvalidated', tier='public')
    resp = app.get('/catalog.ttl', query_string={
        'fq': 'name:({} OR {})'.format(one['name'], two['name'])})
    assert resp.status_code == 200, resp.body[:500]
    graph = Graph().parse(data=resp.body, format='turtle')
    hydra = 'http://www.w3.org/ns/hydra/core#'
    links = [str(o) for p, o in graph.predicate_objects()
             if str(p).startswith(hydra)
             and str(p)[len(hydra):] in ('next', 'first', 'last', 'previous',
                                         'nextPage', 'firstPage', 'lastPage',
                                         'previousPage')]
    assert links, 'expected hydra paging links with 1 dataset per page'
    assert all(' ' not in link for link in links)
