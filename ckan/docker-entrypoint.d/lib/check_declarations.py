"""Fail the image build when an installed CKAN plugin lost its config file.

CKAN's ``@toolkit.blanket.config_declarations`` makes a plugin read
``config_declaration.{yaml,yml,json,toml}`` from its extension's root package
(``ckanext/<name>/``) when the plugin loads. Extensions that forget the file
in MANIFEST.in install fine from PyPI or git and only fail at runtime, with
"Unable to import config_declaration ... FileNotFoundError" and a uwsgi that
serves nothing (ckanext-pages at 28eba99ad85d does exactly this; it is
therefore installed editable, see ckan/requirements-ext.txt).

This check is static: it reads each third-party plugin module's source
instead of importing it, so it needs no CKAN configuration and runs during
``docker build``. CKAN core and the REWI extension are skipped (core ships
its files; the REWI extension is installed editable from the source tree).

Exit status 1 lists every offending plugin.
"""
import importlib.util
import os
import sys
from importlib.metadata import entry_points

SKIP_DISTRIBUTIONS = {'ckan', 'ckanext-rewi_schemas', 'ckanext-rewi-schemas'}
DECLARATION_EXTENSIONS = ('.yaml', '.yml', '.json', '.toml')


def _module_file(module_name):
    """Path of a module's source file, or None if it cannot be located."""
    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, ValueError):
        return None
    return spec.origin if spec and spec.origin else None


def _extension_root(module_name):
    """Directory of the extension root package: ckanext.<name>."""
    parts = module_name.split('.')
    if len(parts) < 2 or parts[0] != 'ckanext':
        return None
    path = _module_file('.'.join(parts[:2]))
    return os.path.dirname(path) if path else None


def _uses_blanket_declarations(path):
    with open(path, encoding='utf-8') as source:
        return 'config_declarations' in source.read()


def _has_declaration(root):
    """True if ``root`` holds config_declaration.<ext> (or a variant such as
    ckanext-dcat's config_declaration_structured_data.yml)."""
    try:
        names = os.listdir(root)
    except OSError:
        return False
    return any(name.startswith('config_declaration')
               and os.path.splitext(name)[1] in DECLARATION_EXTENSIONS
               for name in names)


def find_missing():
    """Yield ``(plugin, module, root)`` for plugins missing their file."""
    for ep in entry_points(group='ckan.plugins'):
        dist = (ep.dist.name if ep.dist else '').lower()
        if dist in SKIP_DISTRIBUTIONS:
            continue
        module_name = ep.value.split(':', 1)[0]
        path = _module_file(module_name)
        if not path or not _uses_blanket_declarations(path):
            continue
        root = _extension_root(module_name)
        if root and not _has_declaration(root):
            yield ep.name, module_name, root


def main():
    missing = list(find_missing())
    for plugin, module, root in missing:
        sys.stderr.write(
            f'plugin {plugin} ({module}) uses blanket.config_declarations but {root} has no '
            'config_declaration file\n')
    if missing:
        return 1
    print('check_declarations: every third-party plugin has its '
          'config_declaration file')
    return 0


if __name__ == '__main__':
    sys.exit(main())
