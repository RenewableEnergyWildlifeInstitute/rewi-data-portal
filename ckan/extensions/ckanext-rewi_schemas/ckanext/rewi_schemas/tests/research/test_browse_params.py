# encoding: utf-8
"""Browse (/search) parameters: tabs, sorts, the old listing links' mapping
and the heading (search_params; plain Python, no CKAN)."""
import ast
import configparser
import os

import pytest

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import search_params as sp

RESEARCH = os.path.dirname(os.path.abspath(sp.__file__))
INI = os.path.normpath(os.path.join(RESEARCH, *(['..'] * 5), 'config',
                                   'ckan.ini.d', '30-research.ini'))

RECORD_SORTS = [value for value, _label in sp.SORT_OPTIONS]


def ungettext(singular, plural, n):
    return singular if n == 1 else plural


# -- tabs, facets, sorts ------------------------------------------------------

def test_view_tabs_add_organizations_but_the_api_tabs_do_not():
    assert sp.VIEW_TAB_KEYS == ('all', 'datasets', 'projects', 'papers',
                                'organizations')
    assert 'organizations' not in sp.TAB_KEYS
    assert sp.normalize_tab('organizations') == 'all'
    assert sp.normalize_view_tab('Organizations') == 'organizations'
    assert sp.normalize_view_tab('paper') == 'papers'
    assert sp.normalize_view_tab('nonsense') == 'all'


def test_tab_for_type():
    assert [sp.tab_for_type(t) for t in ('dataset', 'project', 'paper')] == [
        'datasets', 'projects', 'papers']
    assert sp.tab_for_type('harvest') is None
    assert sp.tab_for_type('') is None


def test_sidebar_has_no_type_facet_but_the_counts_keep_it():
    assert 'dataset_type' not in sp.SIDEBAR_FACETS
    assert 'dataset_type' in sp.FACET_FIELDS
    assert set(sp.SIDEBAR_FACETS) == set(sp.FACET_FIELDS) - {'dataset_type'}


def test_newest_first_is_offered_and_relevance_stays_the_default():
    assert ('metadata_created desc', 'Newest first') in sp.SORT_OPTIONS
    assert sp.DEFAULT_SORT == 'score desc, metadata_modified desc'


def test_org_sort():
    assert sp.org_sort('title desc') == 'title desc'
    for value in (None, '', 'name asc', 'package_count desc', 'x; drop'):
        assert sp.org_sort(value) == 'title asc'


def test_org_list_never_asks_for_package_count():
    assert sp.ORG_LIST_FLAGS['include_dataset_count'] is False


# -- old listing links --------------------------------------------------------

def test_listing_args_kept():
    args, dropped = sp.map_listing_args([
        ('q', 'bat'), ('page', '2'), ('organization', 'alpha'),
        ('tags', 'x'), ('res_format', 'CSV'), ('ext_bbox', '1,2,3,4'),
        ('sort', 'title_string asc')], RECORD_SORTS)
    assert args == [('q', 'bat'), ('page', '2'), ('organization', 'alpha'),
                    ('tags', 'x'), ('res_format', 'CSV'),
                    ('ext_bbox', '1,2,3,4'), ('sort', 'title_string asc')]
    assert dropped is False


def test_listing_args_rename_the_projects_index_keys():
    args, dropped = sp.map_listing_args([
        (cfg.list_key('rewi_taxa'), 'Pronghorn'),
        (cfg.list_key('rewi_states'), 'WY')], RECORD_SORTS)
    assert args == [('rewi_taxa', 'Pronghorn'), ('rewi_states', 'WY')]
    assert dropped is False


@pytest.mark.parametrize('key, value', [
    ('groups', 'a'), ('license_id', 'cc-by'), ('fq', 'private:true'),
    ('_debug', '1'), ('ext_other', 'x'), ('sort', 'views_recent desc'),
    ('rows', '1000'),
])
def test_listing_args_dropped_with_a_notice(key, value):
    args, dropped = sp.map_listing_args([('q', 'bat'), (key, value)],
                                        RECORD_SORTS)
    assert args == [('q', 'bat')]
    assert dropped is True
    assert 'fq' not in dict(args)


def test_listing_args_dropped_silently():
    args, dropped = sp.map_listing_args([
        ('q', ''), ('dataset_type', 'paper'), ('tags', '')], RECORD_SORTS)
    assert args == []
    assert dropped is False


def test_org_index_args():
    args, dropped = sp.map_org_index_args([
        ('q', 'alpha'), ('page', '2'), ('sort', 'title desc')])
    assert (args, dropped) == ([('q', 'alpha'), ('page', '2'),
                                ('sort', 'title desc')], False)
    for sort in ('package_count desc', 'name asc'):
        args, dropped = sp.map_org_index_args([('sort', sort)])
        assert (args, dropped) == ([], True)
    # An organization list has no record filters to carry.
    assert sp.map_org_index_args([('tags', 'x')]) == ([], True)


# -- heading ------------------------------------------------------------------

@pytest.mark.parametrize('tab, count, q, expected', [
    ('all', 70, '', '70 records'),
    ('all', 1, '', '1 record'),
    ('datasets', 9, 'pronghorn', '9 datasets for “pronghorn”'),
    ('datasets', 1, '', '1 dataset'),
    ('projects', 2, '', '2 projects'),
    ('papers', 1, 'eagle', '1 paper for “eagle”'),
    ('organizations', 2, 'alpha', '2 organizations for “alpha”'),
    ('organizations', 1, '  ', '1 organization'),
])
def test_heading(tab, count, q, expected):
    assert sp.heading(tab, count, q, ungettext) == expected


def test_heading_formats_the_number():
    assert sp.heading('all', 1234, '', ungettext,
                      number='{:,}'.format) == '1,234 records'


# -- config and layering ------------------------------------------------------

def test_ini_switches_the_redirects_on():
    if not os.path.isfile(INI):
        pytest.skip('ini fragments are not shipped inside the package')
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(INI, encoding='utf-8')
    assert parser.get('app:main', 'rewi.search.redirect_listing_pages') == \
        'true'


def test_redirects_default_on():
    assert cfg.DEFAULTS['rewi.search.redirect_listing_pages'] is True


@pytest.mark.parametrize('module', ['helpers.py', 'org_listing.py'])
def test_org_data_layer_does_not_import_the_views(module):
    """views -> org_listing -> search_params, and helpers -> org_listing:
    the helpers never reach into the views module."""
    with open(os.path.join(RESEARCH, module), encoding='utf-8') as handle:
        tree = ast.parse(handle.read())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or '')
            imported.update('{}.{}'.format(node.module, a.name)
                            for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not any(name.endswith('research.views') for name in imported)


def test_only_org_listing_calls_organization_list():
    for name in os.listdir(RESEARCH):
        if not name.endswith('.py') or name == 'org_listing.py':
            continue
        with open(os.path.join(RESEARCH, name), encoding='utf-8') as handle:
            assert "'organization_list'" not in handle.read(), name
