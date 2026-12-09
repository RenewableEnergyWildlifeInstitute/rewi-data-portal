# encoding: utf-8
"""Registry of data-package types (architecture.md section 4.2).

A package type is a directory holding ``package_type.yaml``, one Table
Schema per resource role, an optional vendored profile, an ``example/`` and a
``README.md``. Types are discovered from three places, in this order, so a
built-in key can never be shadowed by a later source:

1. the built-in ``package_types/`` directory next to this module;
2. every path in the config option ``rewi.package_types.extra_paths``
   (space-separated);
3. every path returned by an ``IRewiPackageType`` plugin.

Each manifest is checked against ``package_types/manifest.schema.json``,
every Table Schema against frictionless, and the vendored profile against the
sha256 recorded in the manifest. A type that fails any check is logged and
skipped: one bad drop-in directory must never take CKAN down.

Template keys (the value of a resource's ``validation_template``) are
resolved *only* by dictionary lookup in this registry, never by turning the
key into a path. That is what keeps the original path-traversal guard intact:
``'../x'`` is simply a key nobody registered.

This module deliberately has no hard dependency on CKAN, so the registry can
be loaded and tested in plain Python (docs tooling, CI example checks).
"""
import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field as dc_field
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import jsonschema
import yaml

log = logging.getLogger(__name__)

#: Reserved ``rewi_package_type`` value: "not a data package" (R8, R9).
UNVALIDATED = 'unvalidated'
#: Reserved role for files inside a typed dataset that are never validated
#: or loaded (protocols, PDFs, photos of the site).
SUPPLEMENTARY = 'supplementary'
#: Role given to every resource of an ``unvalidated`` dataset.
BLOB = 'blob'
#: Roles that mean "store the file, never validate or load it" (R10).
BLOB_ROLES = frozenset([SUPPLEMENTARY, BLOB])

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN_DIR = os.path.join(HERE, 'package_types')
MANIFEST_NAME = 'package_type.yaml'
MANIFEST_SCHEMA_PATH = os.path.join(BUILTIN_DIR, 'manifest.schema.json')

#: Fallback for ``sync_validation_max_bytes`` and the config option
#: ``rewi.validation.sync_max_bytes`` (10 MiB).
DEFAULT_SYNC_MAX_BYTES = 10485760

#: Package checks implemented by this extension. ``foreign_keys`` is native
#: to frictionless package validation; naming it in a manifest documents the
#: intent and keeps it from being skipped. ``profile`` validates the
#: descriptor against the vendored profile
#: (``packages.validation.profile_issues``). ``unique_keys`` (Table Schema
#: ``uniqueKeys``) and ``exclusive_minimum`` (field property
#: ``rewi:exclusiveMinimum``) are frictionless Checks vendored from the REWI
#: portal standards (``packages.standard_checks``).
BUILTIN_CHECKS = frozenset(['foreign_keys', 'profile', 'unique_keys',
                            'exclusive_minimum'])

#: Table Schema field properties that mark a column as not publishable as is:
#: ``rewi:sensitive`` (withhold) and ``rewi:generalize`` (round before
#: publishing). See PackageType.protected_fields.
PROTECTED_FIELD_MARKERS = ('rewi:sensitive', 'rewi:generalize')

EXTRA_PATHS_OPTION = 'rewi.package_types.extra_paths'

#: ``derive:`` keys (dataset fields filled from the data) and the manifest
#: key each defaults to. ``rewi_facilities`` has no default.
DERIVE_DEFAULTS = {'rewi_states': 'spatial_extent',
                   'rewi_taxa': 'taxon_field',
                   'temporal': 'temporal_extent',
                   'rewi_facilities': None}


class UnknownTemplateError(LookupError):
    """A validation_template key that does not resolve in the registry."""


class InvalidPackageTypeError(ValueError):
    """A package type directory that failed a load-time check."""


@dataclass(frozen=True)
class ResourceSpec:
    """One resource role of a package type."""
    role: str
    schema_path: str
    required: bool = True
    formats: Tuple[str, ...] = ('csv',)
    title: str = ''
    schema_url: Optional[str] = None

    def descriptor_text(self) -> str:
        """The Table Schema exactly as stored on disk.

        Returned as text because that is what the resource ``schema`` field
        holds; ckanext-validation's resource_schema_validator parses it.
        """
        with open(self.schema_path, encoding='utf-8') as schema_file:
            return schema_file.read()

    def descriptor(self) -> Dict[str, Any]:
        return json.loads(self.descriptor_text())

    @property
    def label(self) -> str:
        return self.title or self.role


@dataclass
class PackageType:
    """A loaded, validated package type (architecture.md section 4.3)."""
    key: str
    title: str
    version: str
    spec: str
    conforms_to: Optional[str]
    profile_path: Optional[str]
    profile_sha256: Optional[str]
    resources: Dict[str, ResourceSpec]
    supplementary_allowed: bool
    package_checks: Tuple[str, ...]
    warehouse: Optional[Dict[str, Any]]
    facility_resolution: Optional[Dict[str, Any]]
    taxon_field: Optional[Dict[str, Any]]
    spatial_extent: Optional[Dict[str, Any]]
    temporal_extent: Optional[Dict[str, Any]]
    stats: Optional[Dict[str, Any]]
    sync_validation_max_bytes: Optional[int]
    base_dir: str
    description: str = ''
    source: str = 'builtin'
    #: (role, field) pairs whose Table Schema field carries a
    #: PROTECTED_FIELD_MARKERS property set to true. The portal cannot yet
    #: withhold or round single columns, so a type with any of these cannot
    #: be PUBLIC (access.validators.rewi_tier_protected_fields).
    protected_fields: Tuple[Tuple[str, str], ...] = ()
    #: False hides the type from the dataset form and the /package-types
    #: list for everyone but sysadmins. The type stays valid: existing
    #: datasets keep it, the API accepts it, and its page is reachable.
    listed: bool = True
    #: Dataset fields filled from the data at package validation
    #: (packages.derive): ``derive:`` key -> column spec, with the defaults
    #: of DERIVE_DEFAULTS applied and switched-off keys left out.
    derive: Dict[str, Dict[str, Any]] = dc_field(default_factory=dict)

    @property
    def readme_path(self) -> str:
        return os.path.join(self.base_dir, 'README.md')

    @property
    def example_dir(self) -> str:
        return os.path.join(self.base_dir, 'example')

    @property
    def workbooks_dir(self) -> str:
        return os.path.join(self.base_dir, 'workbooks')

    def workbooks(self) -> List[Dict[str, str]]:
        """The type's Excel workbooks (vendored from the standards), the
        blank data-entry template first: ``[{'name', 'kind'}]`` where kind
        is ``template`` or ``example``."""
        try:
            names = sorted(os.listdir(self.workbooks_dir))
        except OSError:
            return []
        books = [{'name': name,
                  'kind': 'template' if name.endswith('-template.xlsx')
                  else 'example'}
                 for name in names if name.endswith('.xlsx')
                 and os.path.isfile(os.path.join(self.workbooks_dir, name))]
        return sorted(books, key=lambda b: (b['kind'] != 'template', b['name']))

    @property
    def required_roles(self) -> List[str]:
        return [role for role, spec in self.resources.items() if spec.required]

    @property
    def is_warehoused(self) -> bool:
        return bool(self.warehouse)

    def template_key(self, role: str) -> str:
        return '{}/{}'.format(self.key, role)

    def readme(self) -> str:
        try:
            with open(self.readme_path, encoding='utf-8') as readme_file:
                return readme_file.read()
        except (IOError, OSError):
            return ''

    def profile(self) -> Optional[Dict[str, Any]]:
        if not self.profile_path:
            return None
        with open(self.profile_path, encoding='utf-8') as profile_file:
            return json.load(profile_file)

    def to_dict(self) -> Dict[str, Any]:
        """Public, path-free description used by the API and templates."""
        return {
            'key': self.key,
            'title': self.title,
            'description': self.description,
            'version': self.version,
            'spec': self.spec,
            'conforms_to': self.conforms_to,
            'source': self.source,
            'resources': [
                {
                    'role': spec.role,
                    'title': spec.label,
                    'required': spec.required,
                    'formats': list(spec.formats),
                    'template_key': self.template_key(spec.role),
                    'schema_url': spec.schema_url,
                    'schema': spec.descriptor(),
                }
                for spec in self.resources.values()
            ],
            'supplementary_allowed': self.supplementary_allowed,
            'listed': self.listed,
            'package_checks': list(self.package_checks),
            'warehouse': self.warehouse,
            'facility_resolution': self.facility_resolution,
            'taxon_field': self.taxon_field,
            'spatial_extent': self.spatial_extent,
            'temporal_extent': self.temporal_extent,
            'stats': self.stats,
            'sync_validation_max_bytes': self.sync_validation_max_bytes,
            'derive': self.derive,
            'protected_fields': ['{}.{}'.format(role, field)
                                 for role, field in self.protected_fields],
        }


#: key -> PackageType. Swapped in place by load_registry() so modules that
#: imported the name keep seeing the current contents.
REGISTRY: Dict[str, PackageType] = {}
#: check name -> factory returning a frictionless Check, from plugins.
CHECKS: Dict[str, Callable[..., Any]] = {}
#: Load errors from the last load_registry(), keyed by directory.
LOAD_ERRORS: Dict[str, str] = {}

_lock = threading.RLock()
_loaded = False


# -- discovery ---------------------------------------------------------------

def _candidate_dirs(root: str) -> List[str]:
    """Type directories under ``root``: root itself, or its children."""
    root = os.path.abspath(root)
    if os.path.isfile(os.path.join(root, MANIFEST_NAME)):
        return [root]
    if not os.path.isdir(root):
        log.warning('Package type path %s does not exist', root)
        return []
    return [
        os.path.join(root, name) for name in sorted(os.listdir(root))
        if os.path.isfile(os.path.join(root, name, MANIFEST_NAME))
    ]


def _config_extra_paths() -> List[str]:
    try:
        from ckan.plugins import toolkit
    except ImportError:
        return []
    try:
        return toolkit.aslist(toolkit.config.get(EXTRA_PATHS_OPTION) or '')
    except Exception:  # config not initialised (plain-python callers)
        return []


def _plugin_sources() -> Tuple[List[str], Dict[str, Callable]]:
    """Paths and checks from IRewiPackageType implementers, if CKAN is up."""
    try:
        from ckan import plugins
        from ckanext.rewi_schemas.interfaces import IRewiPackageType
    except ImportError:
        return [], {}
    paths, checks = [], {}
    for plugin in plugins.PluginImplementations(IRewiPackageType):
        try:
            paths.extend(plugin.rewi_package_type_paths() or [])
            checks.update(plugin.rewi_package_checks() or {})
        except Exception:
            log.exception('IRewiPackageType plugin %r failed', plugin)
    return paths, checks


# -- load-time checks --------------------------------------------------------

_manifest_validator = None


def _get_manifest_validator():
    global _manifest_validator
    if _manifest_validator is None:
        with open(MANIFEST_SCHEMA_PATH, encoding='utf-8') as schema_file:
            schema = json.load(schema_file)
        cls = jsonschema.validators.validator_for(schema)
        cls.check_schema(schema)
        _manifest_validator = cls(schema)
    return _manifest_validator


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _contained(path: str, roots: Iterable[str]) -> bool:
    real = os.path.realpath(path)
    for root in roots:
        root = os.path.realpath(root)
        if real == root or real.startswith(root + os.sep):
            return True
    return False


def _resolve_file(base_dir: str, rel: str, roots: Iterable[str]) -> str:
    path = os.path.normpath(os.path.join(base_dir, rel))
    if not _contained(path, roots):
        raise InvalidPackageTypeError(
            '{} resolves outside the package type directory'.format(rel))
    if not os.path.isfile(path):
        raise InvalidPackageTypeError('{} does not exist'.format(rel))
    return path


def _check_table_schema(role: str, descriptor: Dict[str, Any],
                        roles: Iterable[str]) -> None:
    """Validate a Table Schema with frictionless plus a foreign-key sanity
    check: references must point at a role of the same type."""
    try:
        from frictionless import Schema
    except ImportError:  # pragma: no cover - frictionless ships with CKAN image
        log.warning('frictionless not installed; Table Schemas not checked')
    else:
        report = Schema.validate_descriptor(descriptor)
        if not report.valid:
            notes = '; '.join(err.note for err in report.errors)
            raise InvalidPackageTypeError(
                'schema for role {} is not a valid Table Schema: {}'.format(
                    role, notes))
    field_names = {f.get('name') for f in descriptor.get('fields', [])}
    for fk in descriptor.get('foreignKeys', []) or []:
        target = (fk.get('reference') or {}).get('resource', '')
        if target and target not in roles:
            raise InvalidPackageTypeError(
                'role {} has a foreign key to unknown role {}'.format(
                    role, target))
        fields = fk.get('fields')
        for name in [fields] if isinstance(fields, str) else fields or []:
            if name not in field_names:
                raise InvalidPackageTypeError(
                    'role {} foreign key names unknown field {}'.format(
                        role, name))


def _check_field_refs(manifest: Dict[str, Any],
                      schemas: Dict[str, Dict[str, Any]]) -> None:
    """Every resource/field the manifest names must exist in its schema, so
    a typo is caught at startup rather than in the Warehouse loader."""
    def fields_of(role):
        if role not in schemas:
            raise InvalidPackageTypeError(
                'manifest refers to unknown role {}'.format(role))
        return {f.get('name') for f in schemas[role].get('fields', [])}

    def check(block, field_keys):
        if not block:
            return
        names = fields_of(block['resource'])
        for key in field_keys:
            if block.get(key) and block[key] not in names:
                raise InvalidPackageTypeError(
                    'field {} not in role {}'.format(
                        block[key], block['resource']))

    check(manifest.get('taxon_field'), ['field'])
    check(manifest.get('spatial_extent'), ['lat', 'lon'])
    check(manifest.get('temporal_extent'), ['start', 'end'])
    resolution = manifest.get('facility_resolution') or {}
    check(resolution.get('explicit'), ['field'])
    check(resolution.get('spatial'), ['lat', 'lon'])
    for role in ((manifest.get('warehouse') or {}).get('targets') or {}):
        fields_of(role)
    derive = manifest.get('derive') or {}
    check(derive.get('rewi_states') or None, ['lat', 'lon'])
    check(derive.get('rewi_taxa') or None, ['field'])
    check(derive.get('temporal') or None, ['start', 'end'])
    check(derive.get('rewi_facilities') or None, ['field'])


def derive_specs(manifest: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The manifest's ``derive:`` block with its defaults applied: a key
    that is absent falls back to its extent key (DERIVE_DEFAULTS), ``false``
    or null switches it off."""
    block = manifest.get('derive') or {}
    specs = {}
    for key, default in DERIVE_DEFAULTS.items():
        spec = block[key] if key in block else (
            manifest.get(default) if default else None)
        if spec:
            specs[key] = dict(spec)
    return specs


def load_package_type(base_dir: str, source: str = 'builtin',
                      known_checks: Iterable[str] = ()) -> PackageType:
    """Load and fully validate one package type directory.

    Raises InvalidPackageTypeError (or a parsing error) on any problem.
    """
    base_dir = os.path.abspath(base_dir)
    with open(os.path.join(base_dir, MANIFEST_NAME), encoding='utf-8') as fh:
        manifest = yaml.safe_load(fh)
    if not isinstance(manifest, dict):
        raise InvalidPackageTypeError('manifest is not a mapping')

    errors = sorted(_get_manifest_validator().iter_errors(manifest),
                    key=lambda e: list(e.absolute_path))
    if errors:
        raise InvalidPackageTypeError('; '.join(
            '{}: {}'.format('/'.join(str(p) for p in e.absolute_path) or '<root>',
                            e.message)
            for e in errors))

    key = manifest['key']
    if key != os.path.basename(base_dir):
        raise InvalidPackageTypeError(
            'key {} does not match directory name {}'.format(
                key, os.path.basename(base_dir)))

    # Every type, built-in or drop-in, must stay inside its own directory.
    roots = [base_dir]

    profile = manifest.get('profile')
    profile_path = profile_sha = None
    if profile:
        profile_path = _resolve_file(base_dir, profile['path'], roots)
        profile_sha = profile['sha256']
        actual = _sha256(profile_path)
        if actual != profile_sha:
            raise InvalidPackageTypeError(
                'profile sha256 mismatch: manifest {} but file is {}'.format(
                    profile_sha, actual))

    roles = list(manifest['resources'])
    resources, schemas = {}, {}
    for role, entry in manifest['resources'].items():
        schema_path = _resolve_file(base_dir, entry['schema'], roots)
        with open(schema_path, encoding='utf-8') as schema_file:
            schemas[role] = json.load(schema_file)
        _check_table_schema(role, schemas[role], roles)
        resources[role] = ResourceSpec(
            role=role,
            schema_path=schema_path,
            required=entry.get('required', True),
            formats=tuple(f.lower() for f in entry.get('formats', ['csv'])),
            title=entry.get('title', ''),
            schema_url=entry.get('schema_url'),
        )

    _check_field_refs(manifest, schemas)
    protected = tuple(
        (role, field.get('name'))
        for role, schema in schemas.items()
        for field in schema.get('fields', [])
        if any(field.get(marker) is True for marker in PROTECTED_FIELD_MARKERS))

    checks = tuple(manifest.get('package_checks', ['foreign_keys']))
    known = BUILTIN_CHECKS.union(known_checks)
    unknown = [name for name in checks if name not in known]
    if unknown:
        raise InvalidPackageTypeError(
            'unknown package check(s): {}'.format(', '.join(unknown)))
    if 'profile' in checks and not profile_path:
        raise InvalidPackageTypeError(
            "package check 'profile' needs a profile")

    ptype = PackageType(
        key=key,
        title=manifest['title'],
        description=(manifest.get('description') or '').strip(),
        version=str(manifest['version']),
        spec=manifest['spec'],
        conforms_to=manifest.get('conforms_to'),
        profile_path=profile_path,
        profile_sha256=profile_sha,
        resources=resources,
        supplementary_allowed=manifest.get('supplementary_allowed', True),
        listed=manifest.get('listed', True),
        package_checks=checks,
        warehouse=manifest.get('warehouse'),
        facility_resolution=manifest.get('facility_resolution'),
        taxon_field=manifest.get('taxon_field'),
        spatial_extent=manifest.get('spatial_extent'),
        temporal_extent=manifest.get('temporal_extent'),
        stats=manifest.get('stats'),
        sync_validation_max_bytes=manifest.get('sync_validation_max_bytes'),
        base_dir=base_dir,
        source=source,
        protected_fields=protected,
        derive=derive_specs(manifest),
    )
    return ptype


def load_registry(extra_paths: Optional[Iterable[str]] = None,
                  include_plugins: bool = True) -> Dict[str, PackageType]:
    """(Re)build REGISTRY from every source and return it.

    ``extra_paths`` defaults to the config option; tests pass their own.
    Invalid types are logged, recorded in LOAD_ERRORS and skipped.
    """
    global _loaded
    plugin_paths, plugin_checks = (
        _plugin_sources() if include_plugins else ([], {}))
    if extra_paths is None:
        extra_paths = _config_extra_paths()

    sources = [(BUILTIN_DIR, 'builtin')]
    sources += [(path, 'config') for path in extra_paths]
    sources += [(path, 'plugin') for path in plugin_paths]

    new_registry: Dict[str, PackageType] = {}
    errors: Dict[str, str] = {}
    for root, source in sources:
        for type_dir in _candidate_dirs(root):
            try:
                ptype = load_package_type(type_dir, source, plugin_checks)
            except Exception as exc:
                errors[type_dir] = str(exc)
                log.error('Skipping package type %s: %s', type_dir, exc)
                continue
            if ptype.key in new_registry:
                errors[type_dir] = 'duplicate key {}'.format(ptype.key)
                log.error('Skipping package type %s: key %s already loaded '
                          'from %s', type_dir, ptype.key,
                          new_registry[ptype.key].base_dir)
                continue
            new_registry[ptype.key] = ptype

    with _lock:
        REGISTRY.clear()
        REGISTRY.update(new_registry)
        CHECKS.clear()
        CHECKS.update(plugin_checks)
        LOAD_ERRORS.clear()
        LOAD_ERRORS.update(errors)
        _loaded = True
    log.info('Loaded %d package types: %s', len(REGISTRY),
             ', '.join(sorted(REGISTRY)))
    return REGISTRY


def ensure_loaded() -> Dict[str, PackageType]:
    """Load lazily, so every plugin implementing IRewiPackageType has been
    instantiated before we ask it for paths."""
    if not _loaded:
        with _lock:
            if not _loaded:
                load_registry()
    return REGISTRY


# -- lookups -----------------------------------------------------------------

def get_type(key: Optional[str]) -> Optional[PackageType]:
    if not key or key == UNVALIDATED:
        return None
    return ensure_loaded().get(key)


def type_keys() -> List[str]:
    return sorted(ensure_loaded())


def is_known_type_key(key: Optional[str]) -> bool:
    return key == UNVALIDATED or key in ensure_loaded()


def resolve_template(key: str) -> Tuple[Optional[PackageType], str, str]:
    """Resolve a validation_template key to (type, role, descriptor_text).

    Accepted forms:
    - ``'<type_key>/<role>'``;
    - ``'supplementary'``, which returns ``(None, 'supplementary', '')``.

    Raises UnknownTemplateError for anything else. Resolution is pure
    dictionary lookup, so no key can name a file outside the registry.
    """
    if not isinstance(key, str) or not key:
        raise UnknownTemplateError(key)
    if key == SUPPLEMENTARY:
        return None, SUPPLEMENTARY, ''
    registry = ensure_loaded()
    if '/' not in key:
        raise UnknownTemplateError(key)
    type_key, _, role = key.partition('/')
    ptype = registry.get(type_key)
    if ptype is None or role not in ptype.resources:
        raise UnknownTemplateError(key)
    return ptype, role, ptype.resources[role].descriptor_text()


def template_choices(type_key: Optional[str] = None,
                     include_supplementary: bool = True) -> List[Dict[str, str]]:
    """Dropdown choices for the resource form.

    With a type key: that type's roles plus ``supplementary`` (if the type
    allows it). Without one: every role of every type, so the form JS can
    filter client-side.
    """
    registry = ensure_loaded()
    if type_key == UNVALIDATED:
        return []
    if type_key:
        types = [registry[type_key]] if type_key in registry else []
    else:
        types = [registry[k] for k in sorted(registry)]
    choices = []
    for ptype in types:
        for spec in ptype.resources.values():
            choices.append({
                'value': ptype.template_key(spec.role),
                'label': '{}: {}'.format(ptype.title, spec.label)
                if not type_key else spec.label,
                'package_type': ptype.key,
                'role': spec.role,
            })
    if include_supplementary and (
            not types or any(t.supplementary_allowed for t in types)):
        choices.append({
            'value': SUPPLEMENTARY,
            'label': 'Supplementary file (not validated)',
            'package_type': '',
        })
    return choices


# -- role from a file name ------------------------------------------------
#
# The resource form (rewi-template-filter in packages/assets/js/
# rewi-packages.js, which mirrors file_stem and role_for_filename) and
# resource_create (plugin.before_resource_create) pick a file's role from its
# name when none was given. These functions are the reference version.

_SEPARATORS = re.compile(r'[\s._-]+')
#: " (2)" / "(2)" that browsers and file managers add to duplicate downloads.
_COPY_MARKER = re.compile(r'\s*\(\d+\)$')


def _name_key(text: str) -> str:
    """Lower case, with runs of spaces, dots, hyphens and underscores as one
    ``_``: "Survey Covariates" and "survey-covariates" -> survey_covariates.
    """
    return _SEPARATORS.sub('_', str(text or '').lower()).strip('_')


def file_stem(filename: Optional[str]) -> str:
    """The comparable base name of a file name, path or URL.

    "C:\\data\\Camtrap Observations (2).CSV" -> camtrap_observations;
    "https://x.org/a/surveys.csv?dl=1" -> surveys. Only the last extension is
    removed, so "sites.csv.gz" -> sites_csv.
    """
    base = str(filename or '').split('#', 1)[0].split('?', 1)[0]
    base = re.split(r'[\\/]', base)[-1]
    base, _ext = os.path.splitext(base)
    return _name_key(_COPY_MARKER.sub('', base))


def _extension(filename: Optional[str]) -> str:
    base = str(filename or '').split('#', 1)[0].split('?', 1)[0]
    return os.path.splitext(re.split(r'[\\/]', base)[-1])[1].lstrip('.') \
        .lower()


def role_for_filename(filename: Optional[str],
                      roles: Iterable[str]) -> Optional[str]:
    """The one role in ``roles`` that ``filename`` names, or None.

    Case, hyphens, underscores and spaces are ignored. A role whose name is
    the whole base name wins ("Surveys.csv" -> surveys). Otherwise the role
    must appear as whole words in it ("surveys_2025.csv",
    "plot-A surveys.csv"); a role found only inside a longer matching role
    is dropped ("opportunistic_observations_v2" -> opportunistic_observations,
    not observations). No match, or two unrelated matches ("sites and
    surveys.csv"), gives None: the caller must not guess.
    """
    stem = file_stem(filename)
    if not stem:
        return None
    by_key = {}
    for role in roles:
        key = _name_key(role)
        if key:
            by_key.setdefault(key, role)
    if stem in by_key:
        return by_key[stem]
    padded = '_{}_'.format(stem)
    found = [key for key in by_key if '_{}_'.format(key) in padded]
    found = [key for key in found
             if not any(other != key and '_{}_'.format(key) in
                        '_{}_'.format(other) for other in found)]
    return by_key[found[0]] if len(found) == 1 else None


def default_role(ptype: Optional[PackageType], url: Optional[str] = None,
                 name: Optional[str] = None,
                 fmt: Optional[str] = None) -> Optional[str]:
    """Role of ``ptype`` for a new file that was given none, or None.

    Tries the file name in ``url`` first (an upload's url is its file name),
    then the resource ``name``. The role is only returned when the file's
    format (or, without one, its extension) is one the role accepts, so a
    "surveys.pdf" report is never put up for validation as the surveys table.
    """
    if ptype is None:
        return None
    for candidate in (url, name):
        role = role_for_filename(candidate, ptype.resources)
        if role is None:
            continue
        kind = (fmt or '').strip().lower() or _extension(url) or \
            _extension(name)
        if kind and kind not in ptype.resources[role].formats:
            return None
        return role
    return None


def type_choices(include_unlisted: bool = False,
                 keep: Optional[str] = None) -> List[Dict[str, str]]:
    """Dataset-form choices: every listed type, then the unvalidated
    pseudo-type last (architecture.md section 4.5).

    Unlisted types (``listed: false``) are left out unless
    ``include_unlisted`` (sysadmins) or the type is ``keep``, the type the
    dataset already has, so editing it never loses its value."""
    registry = ensure_loaded()
    choices = [{'value': key, 'label': registry[key].title}
               for key in sorted(registry, key=lambda k: registry[k].title)
               if registry[key].listed or include_unlisted or key == keep]
    choices.append({
        'value': UNVALIDATED,
        'label': 'Other data – not a data package (unvalidated)',
    })
    return choices


def sync_max_bytes(ptype: Optional[PackageType], fallback: int) -> int:
    if ptype is not None and ptype.sync_validation_max_bytes is not None:
        return int(ptype.sync_validation_max_bytes)
    return int(fallback)
