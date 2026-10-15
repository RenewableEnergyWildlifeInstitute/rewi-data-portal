# encoding: utf-8
"""Loading and validation of the container-app registry (apps/registry.yaml).

The registry is the single place a new container app is declared (R29,
architecture.md section 10.4). Two very different consumers read it:

* the ``rewi_apps`` CKAN plugin, at request time, to decide who may reach an
  app (``/rewi/app-auth/<slug>``) and to draw the ``/apps`` gallery;
* ``apps/tools/gen_caddy.py``, at build time, to write the proxy routes.

So this module deliberately imports nothing from CKAN: the generator loads it
by file path in CI, where CKAN is not installed. It needs only PyYAML and
jsonschema, both pinned in ckan/requirements-ext.txt.
"""
import json
import logging
import os

import jsonschema
import yaml

log = logging.getLogger(__name__)

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           'registry.schema.json')

#: Audience values, ordered from least to most restrictive. Shared with
#: IRewiInsight's ``access`` key so both kinds of app use one vocabulary.
AUDIENCES = ('public', 'logged_in', 'org_member')


class RegistryError(ValueError):
    """The registry document is unusable as a whole, or an entry is invalid.

    ``errors`` lists one human-readable message per problem, so the generator
    can print them all in one CI run instead of failing on the first.
    """

    def __init__(self, errors):
        self.errors = list(errors)
        super(RegistryError, self).__init__('; '.join(self.errors))


def load_schema():
    with open(SCHEMA_PATH) as schema_file:
        return json.load(schema_file)


def _validator():
    schema = load_schema()
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    return cls(schema)


def _describe(error):
    """'[1].audience: 'admins' is not one of [...]' -- a path a human can find."""
    where = ''.join(
        '[{}]'.format(p) if isinstance(p, int) else '.{}'.format(p)
        for p in error.absolute_path
    )
    return '{}: {}'.format(where or '<root>', error.message)


def validate(entries):
    """Return the list of problems with a parsed registry; empty means valid.

    Covers the JSON Schema plus the one rule JSON Schema cannot express:
    slugs must be unique, because each one is a URL prefix and a Caddy route.
    """
    errors = sorted((_describe(e) for e in _validator().iter_errors(entries)))
    if isinstance(entries, list):
        seen = set()
        for index, entry in enumerate(entries):
            slug = entry.get('slug') if isinstance(entry, dict) else None
            if slug is None:
                continue
            if slug in seen:
                errors.append('[{}].slug: duplicate slug {!r}'.format(index, slug))
            seen.add(slug)
    return errors


def parse(text):
    """Parse registry YAML text. An empty document is an empty registry."""
    try:
        entries = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RegistryError(['YAML parse error: {}'.format(exc)]) from exc
    return [] if entries is None else entries


def load_strict(path):
    """Parse and validate the file at ``path``, raising RegistryError on any problem.

    Used by the Caddy generator: a bad entry must fail the build, not silently
    drop a route.
    """
    with open(path) as registry_file:
        entries = parse(registry_file.read())
    errors = validate(entries)
    if errors:
        raise RegistryError(errors)
    return [_with_defaults(entry) for entry in entries]


def load_lenient(path):
    """Parse ``path`` for the running portal, keeping every valid entry.

    The web process must not crash because someone mistyped one entry, but it
    must also fail *closed*: an invalid or missing entry simply does not exist,
    so its auth endpoint answers 404 and Caddy never lets a request through.
    Problems are logged at ERROR so they surface in monitoring.
    """
    if not os.path.isfile(path):
        log.warning('App registry %s not found; no container apps are '
                    'available', path)
        return []
    try:
        with open(path) as registry_file:
            entries = parse(registry_file.read())
    except (RegistryError, IOError, OSError) as exc:
        log.error('App registry %s is unreadable; no container apps are '
                  'available: %s', path, exc)
        return []
    if not isinstance(entries, list):
        log.error('App registry %s must be a YAML list of apps', path)
        return []

    validator = _validator()
    item_schema = validator.schema['items']
    item_validator = type(validator)(item_schema)
    valid, seen = [], set()
    for index, entry in enumerate(entries):
        problems = [_describe(e) for e in item_validator.iter_errors(entry)]
        if not problems and entry['slug'] in seen:
            problems = ['duplicate slug {!r}'.format(entry['slug'])]
        if problems:
            log.error('Skipping app registry entry %d in %s: %s',
                      index, path, '; '.join(problems))
            continue
        seen.add(entry['slug'])
        valid.append(_with_defaults(entry))
    return valid


def _with_defaults(entry):
    entry = dict(entry)
    entry.setdefault('enabled', True)
    entry.setdefault('icon', 'cube')
    return entry


def enabled_apps(entries):
    """Entries that are routed and shown. Disabled ones stay documented only."""
    return [entry for entry in entries if entry.get('enabled', True)]


class CachedRegistry(object):
    """Re-reads the registry file only when its mtime changes.

    The auth endpoint runs on every proxied app request, so parsing YAML and
    validating each time would be wasteful; caching forever would mean a
    restart after every registry edit. Keying on mtime gives both.
    """

    def __init__(self, path):
        self.path = path
        self._stamp = None
        self._entries = []

    def _current_stamp(self):
        try:
            stat = os.stat(self.path)
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def entries(self):
        stamp = self._current_stamp()
        if stamp is None or stamp != self._stamp:
            self._entries = load_lenient(self.path)
            self._stamp = stamp
        return list(self._entries)

    def apps(self):
        """Enabled apps, in registry order."""
        return enabled_apps(self.entries())

    def get(self, slug):
        """The enabled app with this slug, or None."""
        for entry in self.apps():
            if entry['slug'] == slug:
                return entry
        return None
