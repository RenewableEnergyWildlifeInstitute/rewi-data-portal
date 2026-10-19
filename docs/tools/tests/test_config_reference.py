"""Every rewi.* setting the extension reads is documented (R31).

The configuration reference is generated from the ini fragments, plus a
hand-written table of declared keys no fragment sets. A key added in code
but in neither place would be invisible to maintainers, so this test scans
the extension's Python for config keys and fails on any undocumented one.
"""
import os
import re

import hooks

EXT = os.path.join(hooks.REPO_ROOT, hooks.EXTENSION_PKG)
REFERENCE = os.path.join(hooks.REPO_ROOT, 'docs', 'maintainer',
                         'config-reference.md')
KEY = re.compile(r"""['"](rewi\.[a-z0-9_]+\.[a-z0-9_.]*[a-z0-9_])['"]""")
#: Strings that look like keys but are not settings.
NOT_SETTINGS = {'rewi.css'}


def keys_in_code():
    found = set()
    for dirpath, dirnames, filenames in os.walk(EXT):
        dirnames[:] = [d for d in dirnames if d not in ('tests', '__pycache__')]
        for name in filenames:
            if name.endswith('.py'):
                with open(os.path.join(dirpath, name), encoding='utf-8') as fh:
                    found.update(KEY.findall(fh.read()))
    return found - NOT_SETTINGS


def documented_keys():
    keys = set()
    for path in hooks.fragment_paths():
        keys.update(e['key'] for e in hooks.parse_fragment(path))
    with open(REFERENCE, encoding='utf-8') as fh:
        keys.update(re.findall(r'`(rewi\.[a-z0-9_.]+)`', fh.read()))
    return keys


def test_reference_has_the_marker():
    with open(REFERENCE, encoding='utf-8') as fh:
        assert hooks.CONFIG_MARKER in fh.read()


def test_every_setting_in_code_is_documented():
    code = keys_in_code()
    assert 'rewi.access.max_grant_days' in code  # the scan works
    missing = sorted(code - documented_keys())
    assert not missing, 'undocumented settings: {}'.format(', '.join(missing))
