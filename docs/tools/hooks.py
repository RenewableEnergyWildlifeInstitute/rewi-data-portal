"""MkDocs build hooks: render the built-in package types into the docs.

architecture.md section 14 says each package type's ``README.md`` is
rendered both at ``/package-types/<key>`` (by CKAN) and in the docs. Copying
the READMEs into ``docs/`` would give two sources that drift apart, so this
hook reads them straight from
``ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/package_types/``
at build time and adds one generated page per type, plus an index, under
``developer/package-types/``. A new drop-in type directory therefore shows
up in the docs on the next ``make docs`` with no docs edit.

Each generated page holds the type's README, then two things the README does
not repeat: the field table of every resource role (from its Table Schema)
and the manifest itself. The page is built from files only. Nothing here
imports CKAN or the extension, so ``mkdocs build`` runs on a plain Python
with only the docs toolchain (CI's ``docs`` job), and the functions are unit
tested in ``docs/tools/tests/test_hooks.py``.

The registry's own checks (manifest schema, Table Schema validity, profile
sha256) are not repeated: CKAN logs and skips an invalid type, and its tests
cover that. A type directory this hook cannot read is reported as a build
warning, which ``--strict`` turns into a failure, so a broken README never
ships silently.
"""
import json
import logging
import os
import re
from collections.abc import Iterable
from typing import Any

import yaml

log = logging.getLogger('mkdocs.hooks.rewi')

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
EXTENSION_PKG = os.path.join('ckan', 'extensions', 'ckanext-rewi_schemas',
                             'ckanext', 'rewi_schemas')
PACKAGE_TYPES_DIR = os.path.join(REPO_ROOT, EXTENSION_PKG, 'package_types')
MANIFEST_NAME = 'package_type.yaml'
#: Where the generated pages live inside docs_dir.
OUTPUT_DIR = 'developer/package-types'
#: The generated index. It must not be ``index.md``: that would build to the
#: same URL as the hand-written ``developer/package-types.md`` and replace it.
INDEX_PAGE = f'{OUTPUT_DIR}/built-in.md'
#: Links in a README that are relative to the type directory are rewritten
#: to the repository browser, because those files are not part of the site.
REPO_BLOB_URL = 'https://github.com/RenewableEnergyWildlifeInstitute/rewi-data-portal/blob/main/'

_LINK = re.compile(r'(!?\[[^\]]*\])\(([^)\s]+)([^)]*)\)')
_ABSOLUTE = re.compile(r'^(?:[a-z][a-z0-9+.-]*:|#|/)', re.IGNORECASE)


def discover_types(root: str = PACKAGE_TYPES_DIR) -> list[tuple[str, str]]:
    """Return ``(key, directory)`` for every type directory, sorted by key.

    A directory counts when it holds ``package_type.yaml``, matching how the
    registry discovers built-in types. The key is the directory name, which
    the manifest schema requires to equal ``key``.
    """
    if not os.path.isdir(root):
        return []
    found = []
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if os.path.isfile(os.path.join(path, MANIFEST_NAME)):
            found.append((name, path))
    return found


def load_manifest(type_dir: str) -> dict[str, Any]:
    with open(os.path.join(type_dir, MANIFEST_NAME), encoding='utf-8') as fh:
        manifest = yaml.safe_load(fh)
    if not isinstance(manifest, dict):
        # ValueError, not TypeError: callers treat every unreadable manifest
        # alike (skip the type with a build warning).
        raise ValueError(f'{MANIFEST_NAME} is not a mapping')  # noqa: TRY004
    return manifest


def _cell(value: Any) -> str:
    """Make a value safe inside one Markdown table cell."""
    text = '' if value is None else str(value)
    text = ' '.join(text.split())
    return text.replace('|', '\\|')


def _repo_relative(path: str) -> str:
    return os.path.relpath(path, REPO_ROOT).replace(os.sep, '/')


def rewrite_relative_links(markdown: str, type_dir: str) -> str:
    """Point README links relative to the type directory at the repo browser.

    The README is written to be read next to its files (in the repository and
    at ``/package-types/<key>``). In the docs those files do not exist, and a
    dangling link fails the strict build, so ``schemas/x.json`` becomes the
    file's URL in the repository instead.
    """
    def replace(match):
        label, target, rest = match.groups()
        if _ABSOLUTE.match(target):
            return match.group(0)
        resolved = os.path.normpath(os.path.join(type_dir, target))
        return f'{label}({REPO_BLOB_URL}{_repo_relative(resolved)}{rest})'
    return _LINK.sub(replace, markdown)


def read_readme(type_dir: str, manifest: dict[str, Any]) -> str:
    path = os.path.join(type_dir, 'README.md')
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as fh:
            text = fh.read().strip()
    else:
        text = '# {}\n\n{}'.format(manifest.get('title', manifest['key']),
                                   manifest.get('description', '')).strip()
    return rewrite_relative_links(text, type_dir)


def _required(field: dict[str, Any], primary_key: Iterable[str]) -> bool:
    constraints = field.get('constraints') or {}
    return bool(constraints.get('required')) or field.get('name') in primary_key


def field_table(schema: dict[str, Any]) -> str:
    """Render a Table Schema's fields as a Markdown table."""
    primary_key = schema.get('primaryKey') or []
    if isinstance(primary_key, str):
        primary_key = [primary_key]
    lines = ['| Field | Type | Required | Description |',
             '|---|---|---|---|']
    for field in schema.get('fields') or []:
        constraints = field.get('constraints') or {}
        description = field.get('description') or field.get('title') or ''
        if constraints.get('enum'):
            description = '{} One of: {}.'.format(
                description, ', '.join(f'`{_cell(v)}`'
                                       for v in constraints['enum'])).strip()
        ftype = field.get('type', 'any')
        if field.get('format') not in (None, 'default', 'any'):
            ftype = '{} ({})'.format(ftype, field['format'])
        lines.append('| `{}` | {} | {} | {} |'.format(
            _cell(field.get('name')), _cell(ftype),
            'yes' if _required(field, primary_key) else '',
            _cell(description)))
    return '\n'.join(lines)


def _load_schema(type_dir: str, rel: str) -> dict[str, Any] | None:
    path = os.path.normpath(os.path.join(type_dir, rel))
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError) as error:
        log.warning('package type %s: cannot read Table Schema %s: %s',
                    os.path.basename(type_dir), rel, error)
        return None


def roles_section(type_dir: str, manifest: dict[str, Any]) -> str:
    parts = ['## Resource roles',
             '',
             'Each data file in a dataset of this type is uploaded with one '
             'of these roles (the **Template** choice on the resource form, '
             'stored as `validation_template = "{key}/<role>"`). Files with '
             'the role `supplementary` are stored but never validated or '
             'loaded.'.format(key=manifest['key']),
             '']
    for role, spec in (manifest.get('resources') or {}).items():
        spec = spec or {}
        required = spec.get('required', True)
        formats = ', '.join(spec.get('formats') or ['csv'])
        parts.append('### `{}`{}'.format(
            role, ' ({})'.format(spec['title']) if spec.get('title') else ''))
        parts.append('')
        parts.append('{} Formats: {}.'.format(
            'Required.' if required else 'Optional.', formats))
        parts.append('')
        schema = _load_schema(type_dir, spec.get('schema', ''))
        if schema is not None:
            if schema.get('description'):
                parts.append(_cell(schema['description']))
                parts.append('')
            parts.append(field_table(schema))
            parts.append('')
    return '\n'.join(parts)


def manifest_section(type_dir: str) -> str:
    with open(os.path.join(type_dir, MANIFEST_NAME), encoding='utf-8') as fh:
        text = fh.read().rstrip()
    return '\n'.join([
        '## Manifest',
        '',
        'The `package_type.yaml` this page was generated from '
        '([`{}`]({}{})). The contract is described in '
        '[Package types](../package-types.md).'.format(
            _repo_relative(type_dir) + '/', REPO_BLOB_URL.replace(
                '/blob/', '/tree/'), _repo_relative(type_dir)),
        '',
        '```yaml',
        text,
        '```',
    ])


def render_type_page(type_dir: str) -> str:
    """Return the Markdown page for one package type directory."""
    manifest = load_manifest(type_dir)
    warehouse = manifest.get('warehouse')
    if warehouse:
        targets = sorted({t for v in (warehouse.get('targets') or {}).values()
                          for t in (v if isinstance(v, list) else [v])})
        loaded = 'Loaded into the Warehouse: {}.'.format(
            ', '.join(f'`{t}`' for t in targets))
    else:
        loaded = 'Validated only; not loaded into the Warehouse.'
    summary = ('!!! info "Type `{key}`, version {version}"\n'
               '    {loaded} Browse it in the portal at '
               '`/package-types/{key}`, where the schemas and an example '
               'package can be downloaded.').format(
                   key=manifest['key'], version=manifest.get('version', '?'),
                   loaded=loaded)
    # The marker goes last: MkDocs takes a page's title from its first
    # element only when that element is the README's H1.
    return '\n\n'.join([
        read_readme(type_dir, manifest),
        summary,
        roles_section(type_dir, manifest),
        manifest_section(type_dir),
        f'<!-- Generated by docs/tools/hooks.py from {_repo_relative(type_dir)}. Do not edit. -->',
    ]) + '\n'


def render_index(types: list[tuple[str, dict[str, Any]]]) -> str:
    """Return the index page listing every type with its title."""
    rows = ['| Key | Title | Warehouse |', '|---|---|---|']
    for key, manifest in types:
        rows.append('| [`{key}`]({key}.md) | {title} | {wh} |'.format(
            key=key, title=_cell(manifest.get('title', key)),
            wh='loaded' if manifest.get('warehouse') else 'validated only'))
    return '\n'.join([
        '# Built-in package types',
        '',
        '<!-- Generated by docs/tools/hooks.py. Do not edit. -->',
        '',
        'The data-package types the portal ships with '
        '(architecture.md 4.4). Each page is generated from the type '
        'directory under `{}/package_types/`, so it always matches what the '
        'portal validates. The reserved type `unvalidated` (any file, never '
        'validated or loaded) is described in '
        '[Uploading data](../../user/uploading.md#unvalidated-data).'
        .format(EXTENSION_PKG.replace(os.sep, '/')),
        '',
        '\n'.join(rows),
        '',
        ('To add a type of your own, follow the '
         '[package-type tutorial]'
         '(../package-types.md#tutorial-adding-bat_acoustic_v1).'),
        '',
    ])


def generate_pages(root: str = PACKAGE_TYPES_DIR) -> dict[str, str]:
    """Return ``{docs-relative path: markdown}`` for every generated page."""
    pages = {}
    index = []
    for key, type_dir in discover_types(root):
        try:
            manifest = load_manifest(type_dir)
            pages[f'{OUTPUT_DIR}/{key}.md'] = render_type_page(
                type_dir)
        except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
            log.warning('package type %s skipped in the docs: %s', key, error)
            continue
        index.append((key, manifest))
    if not index:
        log.warning('no package types found under %s', root)
    pages[INDEX_PAGE] = render_index(index)
    return pages


# -- configuration reference ------------------------------------------------

#: The fragments CKAN merges into ckan.ini, in the order it merges them.
FRAGMENTS_DIR = os.path.join(REPO_ROOT, 'ckan', 'config', 'ckan.ini.d')
#: Overlays merged after them in dev and staging.
OVERLAY_DIRS = (os.path.join(REPO_ROOT, 'deploy', 'config', 'staging'),
                os.path.join(REPO_ROOT, 'deploy', 'config', 'dev'))
#: Keys the reference documents (the spec: every rewi.* and ckan.auth.* key).
CONFIG_KEY = re.compile(r'^(rewi\.[a-z0-9_.]+|ckan\.auth\.[a-z0-9_]+)$')
#: Marker in maintainer/config-reference.md replaced by the generated tables.
CONFIG_MARKER = '<!-- rewi:config-from-fragments -->'
_PLACEHOLDER = re.compile(r'%\((CKAN_[A-Z0-9_]+)\)s')


def parse_fragment(path: str) -> list[dict[str, str]]:
    """Return the settings of one ini fragment with their comments.

    Each entry is ``{key, value, comment}``. A comment block applies to every
    key that follows it until the next blank line, which is how the fragments
    are written (one comment above a small group of related keys). Section
    banners (``## Name ####``) are dropped, and continuation lines are joined
    into the value, as the entrypoint does before ``ckan config-tool``.
    """
    entries: list[dict[str, str]] = []
    comment: list[str] = []
    current: dict[str, str] | None = None
    with open(path, encoding='utf-8') as fh:
        for raw in fh:
            line = raw.rstrip('\n')
            stripped = line.strip()
            if not stripped:
                comment, current = [], None
                continue
            if stripped.startswith('#'):
                text = stripped.lstrip('#').strip()
                if text and not re.match(r'^.*#{4,}$', stripped):
                    comment.append(text)
                current = None
                continue
            if stripped.startswith('['):
                comment, current = [], None
                continue
            if line[:1].isspace() and current is not None:
                current['value'] = (current['value'] + ' ' + stripped).strip()
                continue
            key, sep, value = line.partition('=')
            if not sep:
                continue
            current = {'key': key.strip(), 'value': value.strip(),
                       'comment': ' '.join(comment)}
            entries.append(current)
    return entries


def fragment_paths() -> list[str]:
    paths = []
    for directory in (FRAGMENTS_DIR,) + OVERLAY_DIRS:
        if os.path.isdir(directory):
            paths.extend(os.path.join(directory, name)
                         for name in sorted(os.listdir(directory))
                         if name.endswith('.ini'))
    return paths


def _value_cell(value: str) -> str:
    if value == '':
        return '*(empty)*'
    shown = _PLACEHOLDER.sub(lambda m: '${' + m.group(1) + '}', value)
    return '`{}`'.format(_cell(shown).replace('`', ''))


def render_config_tables(paths: Iterable[str] | None = None) -> str:
    """Render one table per fragment with every documented key it sets."""
    out = []
    for path in (fragment_paths() if paths is None else paths):
        rows = []
        previous_comment = None
        for entry in parse_fragment(path):
            if not CONFIG_KEY.match(entry['key']):
                continue
            comment = entry['comment']
            if comment and comment == previous_comment:
                description = 'As above.'
            else:
                description = _cell(comment)
            previous_comment = comment
            rows.append('| `{}` | {} | {} |'.format(
                entry['key'], _value_cell(entry['value']), description))
        if not rows:
            continue
        out.append(f'### `{_repo_relative(path)}`')
        out.append('')
        out.append('| Key | Value | Notes |')
        out.append('|---|---|---|')
        out.extend(rows)
        out.append('')
    return '\n'.join(out)


def on_page_markdown(markdown, page, config, files, **kwargs):
    """MkDocs event: fill the configuration reference from the fragments."""
    if CONFIG_MARKER in markdown:
        markdown = markdown.replace(CONFIG_MARKER, render_config_tables())
    return markdown


def expand_nav(nav, pages: dict[str, str]) -> bool:
    """Add one nav entry per generated type page to the section of ``nav``
    that lists the generated index (``developer/package-types/built-in.md``).

    mkdocs.yml names only the index, so a new type directory needs no nav
    edit. Returns whether the index entry was found.
    """
    index = INDEX_PAGE
    for position, item in enumerate(nav or []):
        target = next(iter(item.values())) if isinstance(item, dict) else item
        if target == index:
            title = next(iter(item)) if isinstance(item, dict) else \
                'Built-in package types'
            children = [index] + [
                {key[len(OUTPUT_DIR) + 1:-3]: key}
                for key in sorted(pages) if key != index]
            nav[position] = {title: children}
            return True
        if isinstance(target, list) and expand_nav(target, pages):
            return True
    return False


def on_config(config, **kwargs):
    """MkDocs event: list every generated package-type page in the nav."""
    if config.get('nav') and not expand_nav(config['nav'], generate_pages()):
        log.warning('nav has no %s entry', INDEX_PAGE)
    return config


def on_files(files, config, **kwargs):
    """MkDocs event: add the generated package-type pages."""
    from mkdocs.structure.files import File

    for src_uri, content in generate_pages().items():
        existing = files.get_file_from_path(src_uri)
        if existing is not None:
            files.remove(existing)
        files.append(File.generated(config, src_uri, content=content))
    return files
