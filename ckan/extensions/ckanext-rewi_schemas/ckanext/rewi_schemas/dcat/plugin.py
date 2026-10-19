# encoding: utf-8
"""``rewi_dcat``: DCAT publishing, harvesting and crosswalk (R14).

Implements architecture.md section 9 together with the RDF profile
(profiles.RewiDCATProfile, entry point ``ckan.rdf.profiles: rewi_dcat``).

- **Publishing.** ckanext-dcat serves ``/catalog.*`` and
  ``/dataset/<id>.*`` with ``dcat_us_3 rewi_dcat`` (50-dcat.ini). This
  plugin gives projects and papers URIs under their own routes
  (IDCATURIGenerator) and refuses DCAT output for private datasets
  (chained ``dcat_dataset_show`` auth).
- **Harvesting.** IDCATRDFHarvester turns every harvested RDF record into a
  public, unvalidated REWI dataset owned by the source's organization and
  derives states and taxa; the chained package_create/update in actions.py
  does the same for DCAT-US ``data.json`` sources. Identifiers go to
  ``lineage.external_identifier``.
- **Crosswalk.** ``rewi_crosswalk_show`` and ``ckan rewi-dcat
  crosswalk-doc``.
- **Guard.** Validator ``rewi_harvest_source_guard``: only harvest imports,
  the pipeline and sysadmins may set ``rewi_harvest_source``.
"""
import logging

import ckan.plugins as plugins

from ckanext.dcat.interfaces import IDCATRDFHarvester, IDCATURIGenerator

from ckanext.rewi_schemas.dcat import (actions, auth, cli, crosswalk, harvest,
                                       paging)
from ckanext.rewi_schemas.dcat.lookups import PAPER_TYPE, PROJECT_TYPE

log = logging.getLogger(__name__)


class RewiDcatPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurable)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IClick)
    plugins.implements(IDCATRDFHarvester, inherit=True)
    plugins.implements(IDCATURIGenerator, inherit=True)

    # IConfigurable

    def configure(self, config):
        # ckanext-dcat 2.4.4 puts q/fq into the catalog paging URIs
        # unencoded, so /catalog.ttl?fq=name:(a OR b) is a 500 (paging.py).
        paging.install()

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('rewi_dcat')
        declaration.declare(
            key.rewi.dcat.harvest.location_precision,
            harvest.DEFAULT_LOCATION_PRECISION,
        ).set_description(
            'rewi_location_precision given to harvested records (exact, '
            'county or state). Default exact: their geometry is already '
            'public at the source.')
        declaration.declare(
            key.rewi.dcat.harvest.default_license, harvest.DEFAULT_LICENSE,
        ).set_description(
            'Licence id for harvested records whose source states none. '
            'Records that do state one keep it (architecture.md section 9).')

    # IActions

    def get_actions(self):
        return {
            'rewi_external_identifier_upsert':
                actions.rewi_external_identifier_upsert,
            'rewi_crosswalk_show': actions.rewi_crosswalk_show,
            'package_create': actions.package_create,
            'package_update': actions.package_update,
        }

    # IAuthFunctions

    def get_auth_functions(self):
        return {
            'rewi_external_identifier_upsert':
                auth.rewi_external_identifier_upsert,
            'rewi_crosswalk_show': auth.rewi_crosswalk_show,
            'dcat_dataset_show': auth.dcat_dataset_show,
        }

    # rewi_harvest_source_guard (dcat/validators.py) is registered by
    # rewi_schemas (ext/validators.py), not here: rewi_dataset.json names it,
    # so the schema needs it wherever rewi_schemas is loaded, with or without
    # rewi_dcat, and CKAN refuses a validator name two plugins register.

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # IDCATURIGenerator

    def dataset_uri(self, dataset_dict, default_uri):
        """Projects and papers live at /project/<name> and /paper/<name>,
        which is also where dct:isPartOf and dct:isReferencedBy point.
        Records that carry a URI of their own (harvested) keep it."""
        dataset_type = dataset_dict.get('type')
        if dataset_type not in (PROJECT_TYPE, PAPER_TYPE):
            return None
        if dataset_dict.get('uri') or not dataset_dict.get('name'):
            return None
        for extra in dataset_dict.get('extras') or []:
            if extra.get('key') == 'uri' and extra.get('value') not in (
                    None, '', 'None'):
                return None
        return crosswalk.get().uri(dataset_type, actions.base_uri(),
                                   name=dataset_dict['name'])

    # IDCATRDFHarvester

    def after_parsing(self, rdf_parser, harvest_job):
        """Derive rewi_states and rewi_taxa before the profiles parse."""
        try:
            harvest.enrich_graph(rdf_parser.g)
        except Exception as exc:  # never lose the whole page over this
            log.exception('Could not derive states/taxa for %s',
                          getattr(harvest_job.source, 'url', '?'))
            return rdf_parser, ['REWI state/taxon derivation failed: {}'
                                .format(exc)]
        return rdf_parser, []

    def before_create(self, harvest_object, dataset_dict, temp_dict):
        if dataset_dict:
            actions.prepare_harvested(dataset_dict, harvest_object)

    def before_update(self, harvest_object, dataset_dict, temp_dict):
        if dataset_dict:
            actions.prepare_harvested(dataset_dict, harvest_object)

    def after_create(self, harvest_object, dataset_dict, temp_dict):
        self._record_identifiers(harvest_object, dataset_dict)
        return None

    def after_update(self, harvest_object, dataset_dict, temp_dict):
        self._record_identifiers(harvest_object, dataset_dict)
        return None

    def _record_identifiers(self, harvest_object, dataset_dict):
        if dataset_dict and dataset_dict.get('id'):
            actions.write_identifiers(
                dataset_dict['id'],
                harvest.identifiers(dataset_dict,
                                    harvest_guid=harvest_object.guid))

