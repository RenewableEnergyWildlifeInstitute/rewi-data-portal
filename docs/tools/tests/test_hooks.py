"""Tests for docs/tools/hooks.py (generated package-type pages and the
configuration reference)."""
import json
import os
import textwrap

import hooks
import pytest


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(textwrap.dedent(text))


@pytest.fixture
def type_root(tmp_path):
    root = tmp_path / 'package_types'
    base = root / 'demo_type_v1'
    write(str(base / 'package_type.yaml'), """\
        key: demo_type_v1
        title: "Demo type"
        version: "1.0.0"
        spec: datapackage-v1
        resources:
          things: {schema: schemas/things.json, title: Things}
          extras: {schema: schemas/extras.json, required: false, formats: [csv, xlsx]}
        warehouse:
          mapping: some.module:load
          targets: {things: demo.thing, extras: [demo.extra, demo.extra_b]}
        """)
    write(str(base / 'schemas' / 'things.json'), json.dumps({
        'description': 'One row | per thing',
        'primaryKey': 'thing_id',
        'fields': [
            {'name': 'thing_id', 'type': 'string'},
            {'name': 'kind', 'type': 'string', 'description': 'Kind.',
             'constraints': {'enum': ['a', 'b']}},
            {'name': 'seen', 'type': 'datetime', 'format': 'any',
             'constraints': {'required': True}},
        ]}))
    write(str(base / 'schemas' / 'extras.json'),
          json.dumps({'fields': [{'name': 'x', 'type': 'number'}]}))
    write(str(base / 'README.md'), """\
        # Demo type

        See [the schema](schemas/things.json), [GBIF](https://gbif.org)
        and [below](#example).
        """)
    # A directory without a manifest is not a type.
    os.makedirs(str(root / 'not_a_type'))
    return root


def test_discover_types_lists_manifest_dirs_only(type_root):
    found = hooks.discover_types(str(type_root))
    assert [key for key, _ in found] == ['demo_type_v1']


def test_discover_types_missing_root(tmp_path):
    assert hooks.discover_types(str(tmp_path / 'absent')) == []


def test_relative_readme_links_point_at_the_repository(type_root):
    page = hooks.render_type_page(str(type_root / 'demo_type_v1'))
    assert '[the schema](' + hooks.REPO_BLOB_URL in page
    assert 'schemas/things.json)' in page
    # Absolute and in-page links are untouched.
    assert '[GBIF](https://gbif.org)' in page
    assert '[below](#example)' in page


def test_type_page_has_roles_fields_and_manifest(type_root):
    page = hooks.render_type_page(str(type_root / 'demo_type_v1'))
    assert '### `things` (Things)' in page
    assert 'Required. Formats: csv.' in page
    assert '### `extras`' in page and 'Optional. Formats: csv, xlsx.' in page
    # primaryKey given as a string still marks the field required.
    assert '| `thing_id` | string | yes |' in page
    # format 'any' is the default reading and is not shown.
    assert '| `seen` | datetime | yes |' in page
    assert 'One of: `a`, `b`.' in page
    # Pipes inside cells are escaped so the table stays intact.
    assert 'One row \\| per thing' in page
    assert '```yaml\nkey: demo_type_v1' in page
    assert '`demo.extra`, `demo.extra_b`, `demo.thing`' in page


def test_type_page_without_readme_uses_manifest(type_root):
    os.remove(str(type_root / 'demo_type_v1' / 'README.md'))
    page = hooks.render_type_page(str(type_root / 'demo_type_v1'))
    assert '# Demo type' in page


def test_generate_pages_skips_a_broken_type(type_root, caplog):
    write(str(type_root / 'broken_v1' / 'package_type.yaml'), "- not a mapping\n")
    pages = hooks.generate_pages(str(type_root))
    assert set(pages) == {'developer/package-types/demo_type_v1.md',
                          'developer/package-types/built-in.md'}
    assert 'broken_v1' in caplog.text
    assert '[`demo_type_v1`](demo_type_v1.md)' in pages[
        'developer/package-types/built-in.md']


def test_builtin_types_render():
    """Every shipped type renders, with a page per role."""
    pages = hooks.generate_pages()
    keys = [key for key, _ in hooks.discover_types()]
    assert 'camtrap_dp_1_0_2' in keys and 'rewi_solar_observational_1_0_0' in keys
    for key in keys:
        page = pages[f'developer/package-types/{key}.md']
        manifest = hooks.load_manifest(
            os.path.join(hooks.PACKAGE_TYPES_DIR, key))
        for role in manifest['resources']:
            assert f'### `{role}`' in page


def test_parse_fragment_comments_and_continuations(tmp_path):
    path = tmp_path / '50-x.ini'
    path.write_text(textwrap.dedent("""\
        # file header, dropped
        [app:main]
        ## Section ###########################
        # Explains a and b.
        rewi.x.a = 1
        rewi.x.b =
        other.key = 2

        # Multi-line value.
        ckan.plugins = one two
                       three
        rewi.x.url = %(CKAN_REWI_X_URL)s
        """), encoding='utf-8')
    entries = hooks.parse_fragment(str(path))
    by_key = {e['key']: e for e in entries}
    assert by_key['rewi.x.a']['comment'] == 'Explains a and b.'
    assert by_key['rewi.x.b']['comment'] == 'Explains a and b.'
    assert by_key['rewi.x.b']['value'] == ''
    assert by_key['ckan.plugins']['value'] == 'one two three'
    tables = hooks.render_config_tables([str(path)])
    assert '| `rewi.x.a` | `1` | Explains a and b. |' in tables
    assert '| `rewi.x.b` | *(empty)* | As above. |' in tables
    assert '`${CKAN_REWI_X_URL}`' in tables
    assert 'other.key' not in tables and 'ckan.plugins' not in tables


def test_on_page_markdown_replaces_marker_only_when_present():
    out = hooks.on_page_markdown('a\n' + hooks.CONFIG_MARKER + '\nb',
                                 page=None, config=None, files=None)
    assert hooks.CONFIG_MARKER not in out
    assert '`rewi.access.public_license_id`' in out
    assert hooks.on_page_markdown('plain', None, None, None) == 'plain'


def test_expand_nav_lists_generated_pages():
    nav = [{'Home': 'index.md'},
           {'Developers': [{'Package types': 'developer/package-types.md'},
                           {'Built-in package types':
                            'developer/package-types/built-in.md'}]}]
    pages = {'developer/package-types/built-in.md': '',
             'developer/package-types/b_v1.md': '',
             'developer/package-types/a_v1.md': ''}
    assert hooks.expand_nav(nav, pages)
    assert nav[1]['Developers'][1] == {'Built-in package types': [
        'developer/package-types/built-in.md',
        {'a_v1': 'developer/package-types/a_v1.md'},
        {'b_v1': 'developer/package-types/b_v1.md'}]}
    assert not hooks.expand_nav([{'Home': 'index.md'}], pages)
