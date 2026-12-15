# encoding: utf-8
"""Promotion of a validated data package into the Warehouse
(architecture.md 5.3), plus retraction and replay.

This module is the CKAN-free core of the ``promote_package`` job: it gets a
:class:`LoadRequest` (the package's metadata, its type from the registry and
its input files) and an SQLAlchemy engine connected as wh_loader, and does
steps 1-6 and 8:

1. insert a ``lineage.load_run`` row (``running``); refuse ``unvalidated``
   packages (also blocked by the table's CHECK) and packages whose required
   roles are missing or not ``success``;
2. archive every input under ``evidence_archive/<package>/<load_id>/`` with
   its sha256 (``lineage.resource_version``);
3. COPY each file into ``staging.r<load_id>_<role>``, typed by its Table
   Schema (staging.py);
4.-5. in ONE transaction: delete the package's previous rows from every
   target, run the type's mapping ``load(conn, staging, ctx)`` (which
   resolves facilities, sites and taxa and inserts rows with the lineage
   columns), record unresolved facility values, mark the previous load
   ``superseded`` and this one ``succeeded``, refresh catalog.package;
6. drop the staging tables;
8. on any failure: mark the load ``failed`` with the error in ``warnings``.
   The previous load stays current: its rows were never touched, because
   the slice replacement is a single transaction that rolled back.

The final transaction first re-checks, under the package's lock, that
``catalog.package`` still says the dataset is contributed and not under
embargo (eligibility.py). A dataset switched off while it was loading is
not written: the load is ``refused``. :func:`withdraw` removes the rows of
a dataset that stopped contributing or went under embargo (``withdrawn``);
:func:`retract` those of a deleted dataset (``retracted``).

Step 7 (write-back to CKAN), the audit trail and the mart refresh need CKAN
and live in jobs.py.
"""
import importlib
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

import sqlalchemy as sa

from ckanext.rewi_schemas.warehouse import archive as wh_archive
from ckanext.rewi_schemas.warehouse import catalog, eligibility, facilities
from ckanext.rewi_schemas.warehouse import staging, taxa
from ckanext.rewi_schemas.warehouse.config import Settings

log = logging.getLogger(__name__)

UNVALIDATED = 'unvalidated'
#: Resource-level validation status every required input must have.
SUCCESS = 'success'
#: Schemas whose tables hold package rows (retract sweeps them all).
DOMAIN_SCHEMAS = ('core', 'camtrap', 'movement', 'facility', 'operations',
                  'effort', 'renewable_wildlife_obs')
#: Most taxon names written back to the dataset (rewi_taxa).
MAX_TAXA = 500


class LoadRefused(ValueError):
    """The package may not be loaded at all (no load_run is kept)."""


class LoadError(RuntimeError):
    """The load failed; the previous load stays current."""


class LoadIneligible(LoadError):
    """The dataset stopped being eligible (contribution withdrawn, an
    embargo set, deleted) while the load ran: nothing is written and the
    load is recorded as ``refused``."""


@dataclass
class InputFile:
    """One input of a load: a CKAN resource playing a role of the type."""
    resource_id: str
    role: str
    path: str
    format: str = 'csv'
    name: str = ''
    size: Optional[int] = None
    last_modified: Optional[str] = None
    validation_status: Optional[str] = None
    #: Replays: the sha256 recorded when the file was first archived.
    expected_sha256: Optional[str] = None


@dataclass
class PackageInfo:
    """What the loader needs to know about the CKAN dataset."""
    id: str
    name: str = ''
    owner_org_id: Optional[str] = None
    package_type: Optional[str] = None
    access_tier: Optional[str] = None
    research_project_id: Optional[str] = None
    facility_codes: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, pkg: Dict[str, Any]) -> 'PackageInfo':
        return cls(
            id=pkg['id'], name=pkg.get('name') or '',
            owner_org_id=pkg.get('owner_org') or None,
            package_type=pkg.get('rewi_package_type'),
            access_tier=pkg.get('rewi_access_tier'),
            research_project_id=catalog.uuid_or_none(
                pkg.get('research_project')),
            facility_codes=catalog.as_list(pkg.get('rewi_facilities')))


@dataclass
class LoadRequest:
    package: PackageInfo
    ptype: Any  # registry.PackageType
    files: List[InputFile]
    fingerprint: Optional[str] = None
    triggered_by: str = 'validation'
    ckan_activity_id: Optional[str] = None
    #: Replay of an archived load: hard-link instead of copying, and check
    #: each file against its recorded sha256.
    replay: bool = False


@dataclass
class LoadResult:
    load_id: Optional[int]
    status: str
    row_counts: Dict[str, int] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    facility_matches: Dict[str, Dict[str, int]] = field(default_factory=dict)
    states: List[str] = field(default_factory=list)
    taxa: List[str] = field(default_factory=list)
    temporal_start: Optional[str] = None
    temporal_end: Optional[str] = None
    extent: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Unresolved:
    role: str
    resource_id: Optional[str]
    value: str
    n_rows: int
    suggested_facility_id: Optional[str] = None


class LoadContext(object):
    """What a mapping's ``load(conn, staging, ctx)`` gets besides SQL.

    Mappings insert with :meth:`lineage_columns` / :meth:`lineage_values`
    and the parameters from :meth:`params`, resolve facilities with
    :meth:`resolve_facilities` and join taxa through :meth:`taxa_table`.
    """

    def __init__(self, load_id: int, package: PackageInfo, ptype,
                 staging_tables: Dict[str, str], resource_ids: Dict[str, str],
                 settings: Settings, taxon_ids: Dict[str, Optional[int]]):
        self.load_id = load_id
        self.package = package
        self.ptype = ptype
        self.staging = staging_tables
        self.resource_ids = resource_ids
        self.settings = settings
        self.taxon_ids = taxon_ids
        self.warnings: List[str] = []
        self.unresolved: List[Unresolved] = []
        self.facility_matches: Dict[str, Dict[str, int]] = {}
        self.facility_ids: set = set()
        self._taxa_table: Optional[str] = None

    # -- lineage -------------------------------------------------------------

    @property
    def package_id(self) -> str:
        return self.package.id

    def params(self, role: Optional[str] = None, **extra) -> Dict[str, Any]:
        values = {'package_id': self.package.id,
                  'owner_org_id': self.package.owner_org_id,
                  'load_id': self.load_id,
                  'resource_id': self.resource_ids.get(role) if role else None,
                  'project_id': self.package.research_project_id}
        values.update(extra)
        return values

    @staticmethod
    def lineage_columns() -> str:
        return 'package_id, resource_id, owner_org_id, load_id, src_row'

    @staticmethod
    def lineage_values(alias: str) -> str:
        return ('CAST(:package_id AS uuid), CAST(:resource_id AS uuid), '
                'CAST(:owner_org_id AS uuid), :load_id, '
                'CAST({}._src_row AS integer)'.format(alias))

    def warn(self, message: str) -> None:
        log.warning('load %s: %s', self.load_id, message)
        self.warnings.append(message)

    # -- facilities ----------------------------------------------------------

    @property
    def spatial_match_m(self) -> float:
        resolution = self.ptype.facility_resolution or {}
        value = resolution.get('spatial_match_m')
        return float(value if value is not None
                     else self.settings.spatial_match_m)

    def _resolution_columns(self, role: str):
        resolution = self.ptype.facility_resolution or {}
        explicit = resolution.get('explicit') or {}
        spatial = resolution.get('spatial') or {}
        extent = self.ptype.spatial_extent or {}
        value = pattern = lat = lon = None
        if explicit.get('resource') == role:
            value, pattern = explicit.get('field'), explicit.get('pattern')
        if spatial.get('resource') == role:
            lat, lon = spatial.get('lat'), spatial.get('lon')
        elif extent.get('resource') == role:
            lat, lon = extent.get('lat'), extent.get('lon')
        return value, pattern, lat, lon

    def resolve_facilities(self, conn, role: str,
                           key_column: Optional[str] = None,
                           value_column: Optional[str] = None,
                           pattern: Optional[str] = None,
                           lat_column: Optional[str] = None,
                           lon_column: Optional[str] = None) -> str:
        """Resolve every row of ``staging[role]`` (architecture.md 1.6);
        return a temp table ``(src_row, facility_id, facility_match)``.

        Columns default to the manifest's ``facility_resolution`` (and
        ``spatial_extent`` for the point).
        """
        m_value, m_pattern, m_lat, m_lon = self._resolution_columns(role)
        value_column = value_column or m_value
        pattern = pattern if pattern is not None else m_pattern
        lat_column, lon_column = lat_column or m_lat, lon_column or m_lon
        table = self.staging[role]
        rows = facilities.candidates_from(conn, table, value_column,
                                          lat_column, lon_column)
        facilities.resolve(conn, rows, pattern, self.package.facility_codes,
                           self.spatial_match_m)
        self._record_unresolved(conn, role, table, rows, key_column)
        matches = self.facility_matches.setdefault(
            role, {m: 0 for m in facilities.METHODS})
        for method, count in facilities.Resolution(table, rows).counts(
                ).items():
            matches[method] += count
        self.facility_ids.update(r.facility_id for r in rows if r.facility_id)
        name = '_rewi_fac_{}'.format(''.join(
            c if c.isalnum() else '_' for c in role.lower()))
        return facilities.write_temp_table(conn, name, rows)

    def _record_unresolved(self, conn, role, table, rows, key_column):
        keys = {}
        if key_column:
            keys = dict(conn.execute(sa.text(
                'SELECT _src_row, CAST({} AS text) FROM {}'.format(
                    staging.quote_ident(key_column), table))).fetchall())

        def label(row):
            key = keys.get(row.src_row) or 'row {}'.format(row.src_row)
            if row.lat is not None and row.lon is not None:
                return '{} ({:.5f}, {:.5f})'.format(key, row.lat, row.lon)
            return key

        groups = facilities.unresolved_values(rows, label)
        if not groups:
            return
        suggestions = facilities.nearest(
            conn, [r for r in rows if r.method == facilities.NONE],
            self.spatial_match_m * facilities.SUGGESTION_FACTOR)
        for value, members in sorted(groups.items()):
            suggested = next((suggestions[r.src_row][0] for r in members
                              if r.src_row in suggestions), None)
            self.unresolved.append(Unresolved(
                role=role, resource_id=self.resource_ids.get(role),
                value=value[:1000], n_rows=len(members),
                suggested_facility_id=suggested))

    # -- taxa and partitions ---------------------------------------------------

    def taxa_table(self, conn) -> str:
        """``pg_temp._rewi_taxa(verbatim_name, taxon_id)`` (created once)."""
        if self._taxa_table is None:
            self._taxa_table = taxa.write_temp_table(conn, self.taxon_ids)
        return self._taxa_table

    @staticmethod
    def ensure_gps_partitions(conn, years: Iterable[int]) -> None:
        for year in sorted({int(y) for y in years if y is not None}):
            conn.execute(sa.text('SELECT core.ensure_gps_partition(:y)'),
                         {'y': year})


# -- helpers -----------------------------------------------------------------

def load_mapping(spec: str):
    """The module named by ``warehouse.mapping`` (``module:function``) and
    the function itself."""
    module_name, _, function = spec.partition(':')
    module = importlib.import_module(module_name)
    return module, getattr(module, function or 'load')


def slice_tables(module, ptype) -> List[str]:
    """Tables to clear before a reload, children first."""
    declared = getattr(module, 'SLICE_TABLES', None)
    if declared:
        return list(declared)
    targets = []
    for value in (ptype.warehouse or {}).get('targets', {}).values():
        targets.extend(value if isinstance(value, list) else [value])
    return list(reversed(targets))


def delete_slice(conn, module, ctx: LoadContext) -> Dict[str, int]:
    custom = getattr(module, 'delete_slice', None)
    if callable(custom):
        return custom(conn, ctx) or {}
    deleted = {}
    for table in slice_tables(module, ctx.ptype):
        result = conn.execute(sa.text(
            'DELETE FROM {} WHERE package_id = CAST(:p AS uuid)'.format(
                table)), {'p': ctx.package_id})
        deleted[table] = result.rowcount
    return deleted


def _lock(conn, package_id: str) -> None:
    """Serialise loads, rebuilds and retractions of one package."""
    conn.execute(sa.text("SELECT pg_advisory_xact_lock(hashtext("
                         "'rewi-warehouse:' || :p))"), {'p': package_id})


def check_request(req: LoadRequest) -> None:
    """Refusals that happen before any row is written (R10)."""
    package_type = req.package.package_type or getattr(req.ptype, 'key', None)
    if package_type == UNVALIDATED or req.ptype is None:
        raise LoadRefused(
            'Package {} is not a validated data package; unvalidated data '
            'is stored as files only (R10).'.format(req.package.id))
    if not req.ptype.warehouse:
        raise LoadRefused('Package type {} is not loaded into the '
                          'Warehouse.'.format(req.ptype.key))


def select_inputs(req: LoadRequest) -> Dict[str, InputFile]:
    """role -> input, enforcing required roles and resource validation."""
    by_role: Dict[str, InputFile] = {}
    for item in req.files:
        if item.role not in req.ptype.resources:
            continue  # supplementary/blob files are never loaded
        if item.role in by_role:
            raise LoadError('More than one file has role {}.'.format(
                item.role))
        by_role[item.role] = item
    missing = [role for role in req.ptype.required_roles
               if role not in by_role]
    if missing:
        raise LoadError('Required resource(s) missing: {}.'.format(
            ', '.join(missing)))
    if not req.replay:
        # Every file that will be loaded, required or optional, must have
        # passed its own validation (the package check came on top).
        bad = ['{} ({})'.format(role, f.validation_status or 'not validated')
               for role, f in by_role.items()
               if f.validation_status != SUCCESS]
        if bad:
            raise LoadError('Resources not validated successfully: {}.'
                            .format(', '.join(bad)))
    return by_role


def _start(engine, req: LoadRequest, mapping_version: str) -> int:
    with engine.begin() as conn:
        # A worker killed mid-load leaves a 'running' row; close it.
        conn.execute(sa.text(
            "UPDATE lineage.load_run SET status = 'failed', finished_at = "
            "now(), warnings = warnings || CAST(:w AS jsonb) "
            "WHERE package_id = CAST(:p AS uuid) AND status = 'running' "
            "AND started_at < now() - interval '6 hours'"),
            {'p': req.package.id,
             'w': json.dumps(['abandoned: the worker stopped mid-load'])})
        return conn.execute(sa.text(
            'INSERT INTO lineage.load_run (package_id, owner_org_id, '
            'package_type, type_version, mapping_version, fingerprint, '
            "status, triggered_by, ckan_activity_id) VALUES (CAST(:p AS uuid), "
            "CAST(:org AS uuid), :type, :version, :mapping, :fp, 'running', "
            ':by, :activity) RETURNING load_id'), {
                'p': req.package.id, 'org': req.package.owner_org_id,
                'type': req.package.package_type or req.ptype.key,
                'version': req.ptype.version, 'mapping': mapping_version,
                'fp': req.fingerprint, 'by': req.triggered_by,
                'activity': req.ckan_activity_id}).scalar()


def _archive(req: LoadRequest, inputs: Dict[str, InputFile], load_id: int,
             settings: Settings) -> Dict[str, Dict[str, Any]]:
    target = wh_archive.load_dir(settings.archive_root, req.package.id,
                                 load_id)
    archived = {}
    for role, item in inputs.items():
        info = wh_archive.archive_input(
            item.path, target, item.resource_id, item.format,
            link=req.replay, max_bytes=settings.download_max_bytes)
        if item.expected_sha256 and info['sha256'] != item.expected_sha256:
            raise LoadError(
                'Archived file for {} changed (sha256 {} != {}).'.format(
                    role, info['sha256'], item.expected_sha256))
        archived[role] = info
    return archived


def _record_versions(engine, load_id: int, req: LoadRequest,
                     inputs: Dict[str, InputFile],
                     archived: Dict[str, Dict[str, Any]]) -> None:
    with engine.begin() as conn:
        for role, item in inputs.items():
            info = archived[role]
            conn.execute(sa.text(
                'INSERT INTO lineage.resource_version (resource_id, load_id, '
                'role, sha256, size, last_modified, validation_status, '
                'schema_key, archive_uri) VALUES (CAST(:r AS uuid), :l, '
                ':role, :sha, :size, CAST(:lm AS timestamptz), :vs, :key, '
                ':uri)'), {
                    'r': item.resource_id, 'l': load_id, 'role': role,
                    'sha': info['sha256'], 'size': info['size'],
                    'lm': item.last_modified or None,
                    'vs': item.validation_status,
                    'key': '{}/{}'.format(req.ptype.key, role),
                    'uri': info['path']})


def _taxon_names(engine, ptype, staged: Dict[str, str]) -> List[str]:
    taxon = ptype.taxon_field or {}
    table = staged.get(taxon.get('resource'))
    if not table or not taxon.get('field'):
        return []
    with engine.connect() as conn:
        rows = conn.execute(sa.text('SELECT DISTINCT CAST({} AS text) FROM {}'
                                    .format(staging.quote_ident(
                                        taxon['field']), table)))
        return taxa.clean_names(r[0] for r in rows)


def _write_unresolved(conn, ctx: LoadContext) -> None:
    conn.execute(sa.text(
        "DELETE FROM lineage.unresolved_facility WHERE package_id = "
        "CAST(:p AS uuid) AND status = 'open'"), {'p': ctx.package_id})
    for item in ctx.unresolved:
        conn.execute(sa.text(
            'INSERT INTO lineage.unresolved_facility (package_id, '
            'owner_org_id, resource_id, role, load_id, value, n_rows, '
            'suggested_facility_id) VALUES (CAST(:p AS uuid), '
            'CAST(:org AS uuid), CAST(:r AS uuid), :role, :l, :v, :n, '
            'CAST(:s AS uuid)) ON CONFLICT (package_id, role, value) DO '
            'UPDATE SET load_id = EXCLUDED.load_id, n_rows = EXCLUDED.n_rows, '
            'resource_id = EXCLUDED.resource_id, suggested_facility_id = '
            'EXCLUDED.suggested_facility_id'), {
                'p': ctx.package_id, 'org': ctx.package.owner_org_id,
                'r': item.resource_id, 'role': item.role, 'l': ctx.load_id,
                'v': item.value, 'n': item.n_rows,
                's': item.suggested_facility_id})


def _point_sql(table: str, lat: str, lon: str) -> str:
    return ('SELECT ST_SetSRID(ST_MakePoint(CAST({lon} AS float8), '
            'CAST({lat} AS float8)), 4326) AS pt FROM {table} '
            'WHERE {lat} IS NOT NULL AND {lon} IS NOT NULL').format(
                table=table, lat=staging.quote_ident(lat),
                lon=staging.quote_ident(lon))


def summarise(conn, ctx: LoadContext, result: LoadResult) -> None:
    """States, extent, time span and taxa of the load, from the staging
    tables (written back to the CKAN dataset by jobs.py)."""
    ptype = ctx.ptype
    extent = ptype.spatial_extent or {}
    table = ctx.staging.get(extent.get('resource'))
    if table and extent.get('lat') and extent.get('lon'):
        points = _point_sql(table, extent['lat'], extent['lon'])
        row = conn.execute(sa.text(
            'WITH p AS ({}) SELECT '
            '(SELECT array_agg(DISTINCT s.stusps::text ORDER BY '
            's.stusps::text) FROM core.us_state s JOIN p ON '
            'ST_Intersects(s.geom, p.pt)), '
            '(SELECT ST_AsGeoJSON(ST_Envelope(ST_Collect(pt)), 6) FROM p)'
            .format(points))).first()
        result.states = list(row[0] or [])
        result.extent = row[1]
    temporal = ptype.temporal_extent or {}
    table = ctx.staging.get(temporal.get('resource'))
    if table and temporal.get('start'):
        end = temporal.get('end') or temporal['start']
        row = conn.execute(sa.text(
            "SELECT to_char(min({}), 'YYYY-MM-DD'), "
            "to_char(max({}), 'YYYY-MM-DD') FROM {}".format(
                staging.quote_ident(temporal['start']),
                staging.quote_ident(end), table))).first()
        result.temporal_start, result.temporal_end = row[0], row[1]
    names = sorted({name for name in ctx.taxon_ids})
    if names:
        resolved = dict(conn.execute(sa.text(
            'SELECT m.verbatim_name, t.scientific_name FROM '
            'core.taxon_match m JOIN core.taxon t USING (taxon_id) '
            'WHERE m.verbatim_name = ANY(:n)'), {'n': names}).fetchall())
        result.taxa = sorted({resolved.get(n) or n for n in names})[:MAX_TAXA]


def _finish(conn, ctx: LoadContext, result: LoadResult) -> None:
    conn.execute(sa.text(
        "UPDATE lineage.load_run SET status = 'superseded' WHERE package_id "
        "= CAST(:p AS uuid) AND status = 'succeeded' AND load_id <> :l"),
        {'p': ctx.package_id, 'l': ctx.load_id})
    conn.execute(sa.text(
        "UPDATE lineage.load_run SET status = 'succeeded', finished_at = "
        "now(), row_counts = CAST(:counts AS jsonb), warnings = "
        "CAST(:warnings AS jsonb) WHERE load_id = :l"), {
            'l': ctx.load_id, 'counts': json.dumps(result.row_counts),
            'warnings': json.dumps(result.warnings)})
    catalog.refresh_load_links(conn, ctx.package_id, ctx.load_id)


def _fail(engine, load_id: int, warnings: List[str],
          status: str = 'failed') -> None:
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(
                "UPDATE lineage.load_run SET status = :s, finished_at = "
                "now(), warnings = CAST(:w AS jsonb) WHERE load_id = :l"),
                {'l': load_id, 'w': json.dumps(warnings), 's': status})
    except Exception:
        log.exception('Could not mark load %s %s', load_id, status)


def recheck(conn, package_id: str) -> Optional[str]:
    """Why ``catalog.package`` says the dataset may not be loaded now, or
    None. Validity is the promotion job's check (against the validation
    history); this one closes the race with a dataset switched off, put
    under embargo or deleted while its load ran. Call under :func:`_lock`.
    """
    row = conn.execute(sa.text(
        'SELECT state, type, allow_aggregate_use, embargo_until FROM '
        'catalog.package WHERE id = CAST(:p AS uuid) FOR SHARE'),
        {'p': package_id}).mappings().first()
    if row is None:
        return 'the dataset is not in the catalog mirror'
    reason = eligibility.for_catalog_row(
        dict(row, validation_status=eligibility.SUCCESS)).reason
    return eligibility.REASON_TEXT[reason] if reason else None


def _drop_staging(engine, tables: Iterable[str]) -> None:
    tables = list(tables)
    if not tables:
        return
    try:
        with engine.begin() as conn:
            staging.drop_tables(conn, tables)
    except Exception:
        log.exception('Could not drop staging tables %s', tables)


# -- the public entry points ---------------------------------------------------

def run_load(engine, req: LoadRequest, settings: Settings,
             taxon_fetch: Optional[Callable[[str], Optional[dict]]] = None
             ) -> LoadResult:
    """Load one package. Raises LoadRefused (nothing written) for packages
    that may never be loaded; otherwise returns a LoadResult whose status is
    ``succeeded``, ``failed`` or ``refused`` (no longer eligible)."""
    check_request(req)
    module, mapping = load_mapping(req.ptype.warehouse['mapping'])
    mapping_version = str(getattr(module, 'MAPPING_VERSION', '1'))
    load_id = _start(engine, req, mapping_version)
    result = LoadResult(load_id=load_id, status='running')
    staged: Dict[str, str] = {}
    try:
        inputs = select_inputs(req)
        archived = _archive(req, inputs, load_id, settings)
        _record_versions(engine, load_id, req, inputs, archived)
        with engine.begin() as conn:
            for role, item in inputs.items():
                schema = req.ptype.resources[role].descriptor()
                table, rows = staging.stage_file(
                    conn, load_id, role, schema, archived[role]['path'],
                    item.format)
                staged[role] = table
                result.row_counts['staging.' + role] = rows
        taxon_ids = taxa.resolve(engine, _taxon_names(engine, req.ptype,
                                                      staged), taxon_fetch)
        ctx = LoadContext(load_id, req.package, req.ptype, staged,
                          {role: f.resource_id for role, f in inputs.items()},
                          settings, taxon_ids)
        with engine.begin() as conn:
            _lock(conn, req.package.id)
            conn.execute(sa.text("SET LOCAL TIME ZONE 'UTC'"))
            reason = recheck(conn, req.package.id)
            if reason:
                raise LoadIneligible('Not loaded: {}.'.format(reason))
            delete_slice(conn, module, ctx)
            counts = mapping(conn, dict(staged), ctx) or {}
            result.row_counts = {k: int(v) for k, v in counts.items()}
            result.warnings = list(ctx.warnings)
            result.facility_matches = ctx.facility_matches
            _write_unresolved(conn, ctx)
            summarise(conn, ctx, result)
            _finish(conn, ctx, result)
        result.status = 'succeeded'
        log.info('Load %s of %s succeeded: %s', load_id, req.package.id,
                 result.row_counts)
    except LoadIneligible as exc:
        log.info('Load %s of %s refused: %s', load_id, req.package.id, exc)
        result.status = 'refused'
        result.error = str(exc)
        result.warnings = [result.error]
        _fail(engine, load_id, result.warnings, status='refused')
    except Exception as exc:
        log.exception('Load %s of %s failed', load_id, req.package.id)
        result.status = 'failed'
        result.error = '{}: {}'.format(type(exc).__name__, exc).splitlines()[0]
        result.warnings = list(result.warnings) + [result.error]
        _fail(engine, load_id, result.warnings)
    finally:
        _drop_staging(engine, staged.values())
    return result


def _package_tables(conn) -> List[str]:
    """Every regular or partitioned (not partition) table with a
    package_id column in the domain schemas."""
    rows = conn.execute(sa.text(
        "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = "
        "'package_id' AND NOT a.attisdropped "
        "WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition "
        "AND n.nspname = ANY(:schemas) ORDER BY 1"),
        {'schemas': list(DOMAIN_SCHEMAS)})
    return [r[0] for r in rows]


def retract(engine, package_id: str, ptype=None) -> Dict[str, int]:
    """Delete every Warehouse row of a package and mark its loads
    ``retracted`` (dataset deleted, architecture.md 5.3 step 9)."""
    deleted: Dict[str, int] = {}
    with engine.begin() as conn:
        _lock(conn, package_id)
        if ptype is not None and ptype.warehouse:
            module, _ = load_mapping(ptype.warehouse['mapping'])
            custom = getattr(module, 'retract', None)
            if callable(custom):
                deleted.update(custom(conn, package_id) or {})
            # Children first, so the counts say what each table lost
            # (rather than vanishing in an ON DELETE CASCADE).
            ordered = [t for t in slice_tables(module, ptype)
                       if getattr(module, 'delete_slice', None) is None]
        else:
            ordered = []
        for table in ordered + _package_tables(conn):
            result = conn.execute(sa.text(
                'DELETE FROM {} WHERE package_id = CAST(:p AS uuid)'.format(
                    table)), {'p': package_id})
            if result.rowcount:
                deleted[table] = deleted.get(table, 0) + result.rowcount
        conn.execute(sa.text(
            'DELETE FROM core.facility_alias WHERE source_package_id = '
            'CAST(:p AS uuid)'), {'p': package_id})
        for table in ('lineage.unresolved_facility', 'lineage.unvalidated_blob',
                      'lineage.external_identifier',
                      'literature.paper_dataset'):
            conn.execute(sa.text(
                'DELETE FROM {} WHERE package_id = CAST(:p AS uuid)'.format(
                    table)), {'p': package_id})
        conn.execute(sa.text('DELETE FROM catalog.package WHERE id = '
                             'CAST(:p AS uuid)'), {'p': package_id})
        retracted = conn.execute(sa.text(
            "UPDATE lineage.load_run SET status = 'retracted', finished_at = "
            "coalesce(finished_at, now()) WHERE package_id = CAST(:p AS uuid) "
            "AND status IN ('succeeded', 'running')"), {'p': package_id})
        deleted['lineage.load_run(retracted)'] = retracted.rowcount
    return deleted


def withdraw(engine, package_id: str, ptype=None,
             reason: Optional[str] = None) -> Dict[str, int]:
    """Delete a package's Warehouse rows and mark its current load
    ``withdrawn``: the dataset stopped contributing or went under embargo
    (architecture.md 5.3 step 10, 6.7). Unlike :func:`retract`, the
    catalog.package row, unvalidated-file hashes, identifiers and paper
    links stay: the dataset still exists. Idempotent.

    Rows other packages depend on stay: a mapping lists them in
    ``KEEP_ON_WITHDRAW`` (the facility register keeps ``core.facility`` and
    its aliases, which every other package's facility matches point at).
    """
    deleted: Dict[str, int] = {}
    keep: set = set()
    with engine.begin() as conn:
        _lock(conn, package_id)
        ordered: List[str] = []
        if ptype is not None and ptype.warehouse:
            module, _ = load_mapping(ptype.warehouse['mapping'])
            keep = set(getattr(module, 'KEEP_ON_WITHDRAW', ()) or ())
            if getattr(module, 'delete_slice', None) is None:
                ordered = slice_tables(module, ptype)
        for table in ordered + _package_tables(conn):
            if table in keep:
                continue
            result = conn.execute(sa.text(
                'DELETE FROM {} WHERE package_id = CAST(:p AS uuid)'.format(
                    table)), {'p': package_id})
            if result.rowcount:
                deleted[table] = deleted.get(table, 0) + result.rowcount
        if 'core.facility_alias' not in keep:
            result = conn.execute(sa.text(
                'DELETE FROM core.facility_alias WHERE source_package_id = '
                'CAST(:p AS uuid)'), {'p': package_id})
            if result.rowcount:
                deleted['core.facility_alias'] = result.rowcount
        conn.execute(sa.text(
            "DELETE FROM lineage.unresolved_facility WHERE package_id = "
            "CAST(:p AS uuid) AND status = 'open'"), {'p': package_id})
        conn.execute(sa.text(
            'UPDATE catalog.package SET warehouse_load_id = NULL, synced_at '
            '= now() WHERE id = CAST(:p AS uuid)'), {'p': package_id})
        catalog.refresh_load_links(conn, package_id, None)
        # A load still running is left to its own final re-check, which
        # refuses it once catalog.package says the dataset is ineligible.
        withdrawn = conn.execute(sa.text(
            "UPDATE lineage.load_run SET status = 'withdrawn', warnings = "
            "warnings || CAST(:w AS jsonb) WHERE package_id = CAST(:p AS "
            "uuid) AND status = 'succeeded'"),
            {'p': package_id, 'w': json.dumps(
                ['withdrawn: {}'.format(reason)] if reason else [])})
        deleted['lineage.load_run(withdrawn)'] = withdrawn.rowcount
    return deleted


def latest_load(engine, package_id: str, status: str = 'succeeded'
                ) -> Optional[Dict[str, Any]]:
    with engine.connect() as conn:
        row = conn.execute(sa.text(
            'SELECT * FROM lineage.load_run WHERE package_id = '
            'CAST(:p AS uuid) AND status = :s ORDER BY load_id DESC LIMIT 1'),
            {'p': package_id, 's': status}).mappings().first()
    return dict(row) if row else None


def archived_inputs(engine, load_id: int) -> List[InputFile]:
    """The inputs of an archived load, for a replay."""
    with engine.connect() as conn:
        rows = conn.execute(sa.text(
            'SELECT resource_id::text, role, archive_uri, sha256, size, '
            'last_modified, validation_status FROM lineage.resource_version '
            'WHERE load_id = :l ORDER BY role'), {'l': load_id}).fetchall()
    files = []
    for resource_id, role, uri, sha, size, last_modified, status in rows:
        if not uri or not os.path.isfile(uri):
            raise LoadError('Archived input {} of load {} is missing ({}); '
                            'it may have been pruned.'.format(role, load_id,
                                                              uri))
        files.append(InputFile(
            resource_id=resource_id, role=role, path=uri,
            format=wh_archive.extension_for(uri, None), size=size,
            last_modified=last_modified.isoformat() if last_modified
            else None, validation_status=status, expected_sha256=sha))
    return files


def replay_request(engine, package: PackageInfo, ptype,
                   load: Dict[str, Any]) -> LoadRequest:
    """A LoadRequest repeating ``load`` from its archived inputs."""
    return LoadRequest(package=package, ptype=ptype,
                       files=archived_inputs(engine, load['load_id']),
                       fingerprint=load.get('fingerprint'),
                       triggered_by='rebuild', replay=True,
                       ckan_activity_id=load.get('ckan_activity_id'))


def plan_retention(rows: Sequence[Sequence[Any]], keep: int = 2
                   ) -> Dict[str, List[int]]:
    """package_id -> load ids whose archives to keep.

    ``rows`` are (package_id, load_id, status). Kept: the newest ``keep``
    loads that ever held data (succeeded, superseded, retracted, withdrawn)
    and any
    load still running. Failed loads are never kept.
    """
    by_package: Dict[str, List] = {}
    for package_id, load_id, status in rows:
        by_package.setdefault(str(package_id), []).append((int(load_id),
                                                            status))
    plan = {}
    for package_id, loads in by_package.items():
        loads.sort(reverse=True)
        data = [lid for lid, status in loads
                if status in ('succeeded', 'superseded', 'retracted',
                              'withdrawn')]
        running = [lid for lid, status in loads if status == 'running']
        plan[package_id] = sorted(set(data[:keep] + running))
    return plan


def prune_archive(engine, settings: Settings, dry_run: bool = False
                  ) -> List[str]:
    with engine.connect() as conn:
        rows = conn.execute(sa.text(
            'SELECT package_id::text, load_id, status FROM lineage.load_run'
        )).fetchall()
    plan = plan_retention(rows, settings.archive_keep_loads)
    return wh_archive.prune(settings.archive_root, plan, dry_run=dry_run)
