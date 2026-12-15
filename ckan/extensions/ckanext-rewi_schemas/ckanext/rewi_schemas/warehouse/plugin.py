# encoding: utf-8
"""``rewi_warehouse``: the REWI Wildlife Evidence Warehouse (R3, R4, R10,
R12, R13; architecture.md 1 and 5.2-5.4).

CKAN is the system of record; the Warehouse (database ``rewi_evidence``)
is derived from it and can always be rebuilt from archived inputs. This
plugin keeps it in step:

- **Promotion.** ``after_package_validation`` (IRewiPackageValidation, from
  component packages): on ``success`` with a fingerprint different from the
  last succeeded load, enqueue ``jobs.promote_package`` on queue
  ``evidence`` as ``rewi-promote-<package_id>``, but only while the dataset
  is contributed and not under embargo (eligibility.py). A failure does
  nothing: the last good load stays current.
- **Contribution and embargo.** After every dataset save
  (``jobs.follow_eligibility``, run once CKAN commits and independent of
  the mirror): a dataset that stopped contributing or went under embargo
  has its rows withdrawn (``rewi-withdraw-<package_id>``); one that started
  contributing, or whose embargo ended, is promoted.
- **Catalog mirror.** ``after_dataset_create/update/delete``: upsert
  ``catalog.package`` (or ``catalog.project`` / ``catalog.paper`` and the
  ``literature`` links) right after CKAN commits, register unvalidated and
  supplementary files in ``lineage.unvalidated_blob`` (their sha256 is
  computed by a small ``evidence`` job; their content is never parsed,
  R10), refresh the marts when tier or aggregate use changed, and enqueue
  ``retract_package`` when a dataset is deleted.
- **API, pages, CLI.** actions.py, views.py (``/ckan-admin/warehouse``),
  cli.py (``ckan rewi-warehouse``).

A CKAN without Warehouse URLs (unit tests of other components) keeps
working: the hooks do nothing when ``rewi.warehouse.loader_url`` is empty.
"""
import logging
from typing import Any, Dict

from sqlalchemy import event

import ckan.model as model
from ckan import plugins
from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.interfaces import IRewiPackageValidation
from ckanext.rewi_schemas.warehouse import actions, cli, db, eligibility
from ckanext.rewi_schemas.warehouse import jobs, views
from ckanext.rewi_schemas.warehouse import config as wh_config

log = logging.getLogger(__name__)

#: Dataset types mirrored into catalog.* (component research adds project
#: and paper).
MIRRORED_TYPES = ('dataset', 'project', 'paper')


def _after_commit(callback) -> None:
    """Run ``callback`` once CKAN's transaction commits (so a rolled-back
    save never reaches the Warehouse, and the worker sees committed rows)."""
    event.listen(model.Session(), 'after_commit',
                 lambda session: callback(), once=True)


@toolkit.chained_action
def dataset_purge(original_action, context, data_dict):
    """CKAN's ``dataset_purge``, then the record leaves the catalog mirror.

    A purge fires no IPackageController hook, so without this the purged
    dataset's ``catalog.package`` row (and its loaded rows) stayed until the
    nightly ``sync-catalog --full``, and the home page's stat cards
    (``mart.public_stats``) counted it meanwhile (49 datasets of 47,
    2026-12-15). The id and type are read before the purge removes them."""
    pkg_obj = model.Package.get((data_dict or {}).get('id') or '')
    record = None
    if pkg_obj is not None and pkg_obj.type in MIRRORED_TYPES:
        record = {'id': pkg_obj.id, 'type': pkg_obj.type,
                  'state': 'deleted', 'owner_org': pkg_obj.owner_org}
    result = original_action(context, data_dict)
    if record is not None and db.is_configured('loader'):
        mirror(record)  # never raises; the nightly sync repairs a failure
    return result


def mirror(pkg: Dict[str, Any]) -> None:
    """Write one record to the catalog mirror, then queue follow-ups:
    blob hashes, retraction, mart refresh, and a promotion or withdrawal
    when the dataset's eligibility changed (``jobs.follow_eligibility``; a
    withdrawal is queued even when the mirror write fails, so stopping
    contribution never waits for the nightly repair).

    Never raises: the Warehouse is derived data, a failure is logged and
    ``ckan rewi-warehouse sync-catalog --full`` (nightly) repairs it.
    """
    outcome = None
    try:
        with db.get_engine('loader').begin() as conn:
            outcome = jobs.sync_record(conn, pkg)
    except Exception:
        log.exception('Catalog mirror of %s failed; the nightly '
                      'sync-catalog will retry', pkg.get('id'))
    if outcome is not None:
        jobs.follow_up(outcome, pkg['id'])
    try:
        jobs.follow_eligibility(pkg, (outcome or {}).get('eligible_before'))
    except Exception:
        log.exception('Could not follow the eligibility of %s',
                      pkg.get('id'))


class RewiWarehousePlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.IPackageController, inherit=True)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IClick)
    plugins.implements(IRewiPackageValidation)

    # IConfigurer

    def update_config(self, config_):
        # templates/admin/base.html adds the Warehouse tab to the
        # sysadmin pages (CKAN 2.11 has no admin-tab registry).
        toolkit.add_template_directory(config_, 'templates')

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('REWI Wildlife Evidence Warehouse '
                             '(rewi_warehouse)')
        warehouse = key.rewi.warehouse
        for name, purpose in (
                ('owner_url', 'wh_owner: alembic DDL only '
                              '(ckan rewi-warehouse upgrade)'),
                ('loader_url', 'wh_loader: promotion and the catalog '
                               'mirror'),
                ('mart_url', 'wh_mart: web reads of mart.* and '
                             'core.v_facility_public'),
                ('dossier_url', 'wh_dossier: the sysadmin facility '
                                'dossier')):
            declaration.declare(getattr(warehouse, name), '').set_description(
                'rewi_evidence connection URL for {}.'.format(purpose))
        defaults = wh_config.DEFAULTS
        prefix = wh_config.PREFIX
        declaration.declare_int(
            warehouse.spatial_match_m, defaults[prefix + 'spatial_match_m']
        ).set_description('Metres within which a point matches a facility '
                          'when the package type sets no spatial_match_m.')
        declaration.declare(warehouse.archive_path, '').set_description(
            'Input archive root; default <ckan.storage_path>/'
            'evidence_archive.')
        declaration.declare(warehouse.boundaries_path, '').set_description(
            'Where load-boundaries caches the boundary files; default '
            '<ckan.storage_path>/evidence_boundaries.')
        declaration.declare_bool(
            warehouse.gbif_enabled, defaults[prefix + 'gbif_enabled']
        ).set_description('Match taxon names against the GBIF backbone.')
        declaration.declare(
            warehouse.gbif_match_url, defaults[prefix + 'gbif_match_url'])
        declaration.declare_int(
            warehouse.gbif_timeout, defaults[prefix + 'gbif_timeout'])
        declaration.declare_int(
            warehouse.promote_job_timeout,
            defaults[prefix + 'promote_job_timeout']).set_description(
            'rq timeout (seconds) of one promotion job.')
        declaration.declare_int(
            warehouse.download_max_bytes,
            defaults[prefix + 'download_max_bytes']).set_description(
            'Largest input a load archives (linked resources are '
            'downloaded).')
        declaration.declare_int(
            warehouse.archive_keep_loads,
            defaults[prefix + 'archive_keep_loads']).set_description(
            'Archived loads kept per package: the current and the previous.')
        declaration.declare_int(
            warehouse.dossier_detail_limit,
            defaults[prefix + 'dossier_detail_limit'])
        declaration.declare_int(
            warehouse.statement_timeout_ms,
            defaults[prefix + 'statement_timeout_ms']).set_description(
            'Statement timeout of the web read-only roles (mart, dossier).')
        declaration.declare(warehouse.uswtdb_url,
                            defaults[prefix + 'uswtdb_url'])
        declaration.declare(warehouse.uspvdb_url,
                            defaults[prefix + 'uspvdb_url'])
        declaration.declare(warehouse.bcr_url, '').set_description(
            'NABCI Bird Conservation Regions shapefile zip (no stable '
            'public URL; set with bcr_sha256).')
        declaration.declare(warehouse.bcr_sha256, '')
        declaration.declare(
            warehouse.confidential_tiers,
            defaults[prefix + 'confidential_tiers']).set_description(
            'Access tiers whose facility packages register confidential '
            'facilities (public location: county centroid).')
        from ckanext.rewi_schemas.warehouse.analysts import config as wha
        access = key.rewi.warehouse_access
        for name, purpose in (
                ('max_days', 'Longest Warehouse access grant, in days '
                             '(renewal is a new request).'),
                ('request_expiry_days', 'Undecided Warehouse access requests '
                                        'expire after this many days.'),
                ('link_days', 'Days a one-time password link works.'),
                ('reminder_days', 'Analysts are warned this many days '
                                  'before their access ends.'),
                ('extract_max_mb', 'Largest Warehouse extract (MB of '
                                   'CSV).')):
            declaration.declare_int(getattr(access, name),
                                    wha.DEFAULTS[wha.PREFIX + name]
                                    ).set_description(purpose)
        declaration.declare(access.extract_path, '').set_description(
            'Where Warehouse extracts are kept (private, not a CKAN '
            'resource); default <ckan.storage_path>/warehouse_extracts.')
        declaration.declare(access.terms_version,
                            wha.DEFAULTS[wha.PREFIX + 'terms_version']
                            ).set_description(
            'The version of the Warehouse access terms a requester '
            'accepts.')
        declaration.declare(access.database_name,
                            wha.DEFAULTS[wha.PREFIX + 'database_name']
                            ).set_description(
            'Database name shown to analysts.')

    # IRewiPackageValidation

    def after_package_validation(self, package_id, status, fingerprint,
                                 report):
        if status != 'success' or not db.is_configured('loader'):
            return
        ptype = registry.get_type((report or {}).get('package_type')) or \
            self._type_of(package_id)
        if ptype is None or not ptype.is_warehoused:
            return  # validated only (e.g. rewi_observational_1_0_0)
        pkg = jobs.show_package(package_id)
        elig = eligibility.for_package(pkg or {}, validation_status=status)
        if pkg is None or not elig.loadable:
            # Valid but not loaded: the org dashboard lists it as not
            # contributed or embargoed (architecture.md 5.2, step 4).
            log.info('Package %s is valid but not promoted: %s', package_id,
                     eligibility.REASON_TEXT[elig.reason or
                                             eligibility.NOT_ACTIVE])
            return
        try:
            if jobs.last_loaded_fingerprint(package_id) == fingerprint:
                log.info('Package %s already loaded at %s', package_id,
                         fingerprint)
                return
        except Exception:
            log.warning('Could not read the last load of %s; promoting',
                        package_id, exc_info=True)
        jobs.enqueue_promotion(package_id, fingerprint)

    @staticmethod
    def _type_of(package_id):
        pkg = model.Package.get(package_id)
        return registry.get_type(pkg.extras.get('rewi_package_type')) \
            if pkg is not None else None

    # IPackageController

    def after_dataset_create(self, context, pkg_dict):
        self._mirror_later(pkg_dict)

    def after_dataset_update(self, context, pkg_dict):
        self._mirror_later(pkg_dict)

    def after_dataset_delete(self, context, pkg_dict):
        self._mirror_later(pkg_dict, deleted=True)

    def _mirror_later(self, pkg_dict, deleted=False):
        if not db.is_configured('loader'):
            return
        package_id = (pkg_dict or {}).get('id')
        pkg_obj = model.Package.get(package_id) if package_id else None
        if pkg_obj is None or pkg_obj.type not in MIRRORED_TYPES:
            return
        if deleted or pkg_obj.state == 'deleted':
            record = {'id': pkg_obj.id, 'type': pkg_obj.type,
                      'state': 'deleted', 'owner_org': pkg_obj.owner_org}
        else:
            # The full, validated dict (organization, resources, extras)
            # as of this transaction; written once it commits.
            try:
                record = jobs.show_package(pkg_obj.id)
            except Exception:
                log.exception('Could not read %s for the catalog mirror',
                              pkg_obj.id)
                return
            if record is None:
                return
        _after_commit(lambda: mirror(record))

    # IActions / IAuthFunctions

    def get_actions(self):
        from ckanext.rewi_schemas.warehouse.analysts import actions as wha
        return dict(actions.get_actions(), dataset_purge=dataset_purge,
                    **wha.get_actions())

    def get_auth_functions(self):
        from ckanext.rewi_schemas.warehouse.analysts import actions as wha
        return dict(actions.get_auth_functions(), **wha.get_auth_functions())

    # IBlueprint

    def get_blueprint(self):
        from ckanext.rewi_schemas.warehouse.analysts import views as wha
        return views.get_blueprints() + wha.get_blueprints()

    # IClick

    def get_commands(self):
        return cli.get_commands()
