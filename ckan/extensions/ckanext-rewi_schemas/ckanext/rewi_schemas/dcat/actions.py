# encoding: utf-8
"""Actions of ``rewi_dcat``: the identifier crosswalk and harvest support.

- ``rewi_external_identifier_upsert``: write a record's harvest GUID,
  ``dct:identifier`` and DOI to ``lineage.external_identifier`` (sysadmin
  only; the harvester calls it internally).
- ``rewi_crosswalk_show``: local datasets and papers that share a DOI or
  identifier with a record (anyone who may see the record).
- chained ``package_create`` / ``package_update``: mark harvest imports
  for validators.rewi_harvest_source_guard and prepare records from
  harvesters that have no IDCATRDFHarvester hooks, i.e. the DCAT-US
  ``data.json`` harvester (``dcat_json``). The RDF harvester is prepared by
  the hooks in plugin.py. package_update also keeps a harvested record's
  ``rewi_harvest_source`` when an edit leaves it out.
"""
import json
import logging
from typing import Any, Dict, List, Optional

import ckan.plugins.toolkit as tk
from ckan import model

from ckanext.rewi_schemas.dcat import (crosswalk, derive, harvest, lineage,
                                       validators)

log = logging.getLogger(__name__)

#: package_extra keys that hold identifiers of a record. Scheming fields
#: (a paper's ``doi``) are stored in package_extra too.
IDENTIFIER_KEYS = ('doi', 'guid', 'identifier', 'uri')
LIST_IDENTIFIER_KEYS = ('alternate_identifier',)
MAX_IDENTIFIERS = 20

RDF_HARVESTER = 'dcat_rdf'
JSON_HARVESTER = 'dcat_json'


# -- configuration ------------------------------------------------------------

def location_precision() -> str:
    return tk.config.get('rewi.dcat.harvest.location_precision') or \
        harvest.DEFAULT_LOCATION_PRECISION


def default_license() -> str:
    return tk.config.get('rewi.dcat.harvest.default_license') or \
        harvest.DEFAULT_LICENSE


def base_uri() -> str:
    from ckanext.dcat.utils import catalog_uri
    return catalog_uri().rstrip('/')


def schema_field_names(dataset_type: str = 'dataset') -> List[str]:
    """Dataset field names of the live scheming schema (fallback: the
    shared-contract list)."""
    try:
        schema = tk.get_action('scheming_dataset_schema_show')(
            {}, {'type': dataset_type})
        return [f['field_name'] for f in schema['dataset_fields']]
    except (KeyError, tk.ObjectNotFound):
        return sorted(harvest.CONTRACT_FIELDS)


def license_resolver():
    from ckanext.rewi_schemas.dcat import lookups
    register = lookups.license_register()
    cw = crosswalk.get()
    return lambda value: crosswalk.license_id_for(value, register, cw)


# -- harvest support ----------------------------------------------------------

def current_harvest_object(package_id: Optional[str]):
    """The current HarvestObject that is importing ``package_id``, or None.

    The harvesters set ``harvest_object.package_id`` (and ``current``)
    before calling package_create / package_update, so this identifies a
    harvest import without trusting anything in the dataset dict.
    """
    if not package_id:
        return None
    try:
        from ckanext.harvest.model import HarvestObject
    except ImportError:
        return None
    return (model.Session.query(HarvestObject)
            .filter(HarvestObject.package_id == package_id)
            .filter(HarvestObject.current.is_(True))
            .order_by(HarvestObject.gathered.desc())
            .first())


def source_owner_org(source) -> Optional[str]:
    """The organization of a harvest source (the source is itself a
    ``harvest``-type package carrying ``owner_org``)."""
    if source is None:
        return None
    pkg = model.Package.get(source.id)
    return pkg.owner_org if pkg is not None else None


def prepare_harvested(dataset: Dict[str, Any], harvest_object
                      ) -> Dict[str, Any]:
    """harvest.prepare with this site's configuration and the source's
    URL and organization."""
    source = harvest_object.source if harvest_object is not None else None
    if source is None and harvest_object is not None and harvest_object.job:
        source = harvest_object.job.source
    source_url = source.url if source is not None else ''
    return harvest.prepare(
        dataset,
        source_url=source_url,
        owner_org=source_owner_org(source),
        schema_fields=schema_field_names(),
        location_precision=location_precision(),
        default_license=default_license(),
        license_resolver=license_resolver(),
    )


def write_identifiers(package_id: str, rows: List[Dict[str, str]]):
    """rewi_external_identifier_upsert as the site user. Never raises: a
    Warehouse problem must not fail the harvest of a record."""
    if not rows:
        return None
    try:
        return tk.get_action('rewi_external_identifier_upsert')(
            {'ignore_auth': True, 'user': _site_user()},
            {'package_id': package_id, 'identifiers': rows})
    except Exception:
        log.exception('Could not record identifiers of %s', package_id)
        return None


def _site_user() -> str:
    return tk.get_action('get_site_user')({'ignore_auth': True}, {})['name']


def _datajson_record(harvest_object) -> Optional[Dict[str, Any]]:
    try:
        record = json.loads(harvest_object.content or '')
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _harvest_prepare(context, data_dict):
    """Recognise a harvest import and prepare it if no RDF hook did.

    Every harvest import is marked with ``context['rewi_harvest_import']``,
    which lets validators.rewi_harvest_source_guard accept the
    ``rewi_harvest_source`` the import carries. Records from sources without
    RDF hooks (``data.json``) are also prepared here. Returns
    (harvest_object, source_type) when this function prepared the record,
    else (None, None).
    """
    if (not context.get('ignore_auth') or context.get('rewi_internal')
            or not isinstance(data_dict, dict)):
        # Only harvest imports run with ignore_auth and without the
        # pipeline's rewi_internal flag; user edits are never rewritten.
        return None, None
    harvest_object = current_harvest_object(data_dict.get('id'))
    if harvest_object is None:
        return None, None
    # Trustworthy: ignore_auth cannot come from a request, and the
    # HarvestObject pointing at this id was written by the harvester.
    context[validators.HARVEST_CONTEXT_FLAG] = True
    source = harvest_object.source
    source_type = source.type if source is not None else None
    if source_type == RDF_HARVESTER:
        return None, None  # prepared by the IDCATRDFHarvester hooks
    if source_type == JSON_HARVESTER:
        record = _datajson_record(harvest_object)
        if record:
            harvest.merge_datajson(data_dict, record)
    prepare_harvested(data_dict, harvest_object)
    return harvest_object, source_type


def _after_harvest_write(harvest_object, source_type, data_dict):
    dct_identifier = None
    if source_type == JSON_HARVESTER:
        record = _datajson_record(harvest_object) or {}
        dct_identifier = record.get('identifier')
    write_identifiers(data_dict['id'], harvest.identifiers(
        data_dict, harvest_guid=harvest_object.guid,
        dct_identifier=dct_identifier))


@tk.chained_action
def package_create(original_action, context, data_dict):
    harvest_object, source_type = _harvest_prepare(context, data_dict)
    result = original_action(context, data_dict)
    if harvest_object is not None:
        _after_harvest_write(harvest_object, source_type, data_dict)
    return result


@tk.chained_action
def package_update(original_action, context, data_dict):
    validators.keep_harvest_source(data_dict)
    harvest_object, source_type = _harvest_prepare(context, data_dict)
    result = original_action(context, data_dict)
    if harvest_object is not None:
        _after_harvest_write(harvest_object, source_type, data_dict)
    return result


# -- rewi_external_identifier_upsert ------------------------------------------

def rewi_external_identifier_upsert(context, data_dict):
    """Replace a record's external identifiers in the Warehouse.

    :param package_id: the CKAN dataset id or name
    :param identifiers: list of ``{'scheme', 'value'}``; schemes are
        ``doi``, ``dct_identifier``, ``harvest_guid``, ``movebank_study_id``
    :param schemes: optional list of schemes to replace (default: the
        harvest schemes plus those in ``identifiers``)
    :returns: ``{'package_id', 'status': 'written'|'skipped', 'written',
        'reason'}``
    """
    tk.check_access('rewi_external_identifier_upsert', context, data_dict)
    package_id = tk.get_or_bust(data_dict, 'package_id')
    pkg = model.Package.get(package_id)
    if pkg is None:
        raise tk.ObjectNotFound('Dataset not found')
    raw = data_dict.get('identifiers') or []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise tk.ValidationError(
                {'identifiers': ['Must be a JSON list']}) from None
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        raise tk.ValidationError(
            {'identifiers': ['Must be a list of {scheme, value} objects']})
    try:
        rows = lineage.clean_rows(raw)
        schemes = data_dict.get('schemes')
        if schemes is not None:
            schemes = harvest.as_list(schemes)
            unknown = set(schemes) - lineage.SCHEMES
            if unknown:
                raise ValueError('Unknown scheme(s): {}'.format(
                    ', '.join(sorted(unknown))))
    except ValueError as exc:
        raise tk.ValidationError({'identifiers': [str(exc)]}) from exc
    try:
        written = lineage.replace_identifiers(pkg.id, rows, schemes)
    except lineage.Skipped as exc:
        log.warning('lineage.external_identifier not written for %s: %s',
                    pkg.id, exc)
        return {'package_id': pkg.id, 'status': 'skipped', 'written': 0,
                'reason': str(exc)}
    return {'package_id': pkg.id, 'status': 'written', 'written': written}


# -- rewi_crosswalk_show ------------------------------------------------------

def _doi_variants(doi: str) -> List[str]:
    """Spellings a DOI is stored under in package_extra values."""
    return [doi, 'doi:' + doi, 'https://doi.org/' + doi,
            'http://doi.org/' + doi, 'https://dx.doi.org/' + doi,
            'http://dx.doi.org/' + doi]


def record_identifiers(pkg_dict: Dict[str, Any]) -> List[Dict[str, str]]:
    """The identifiers of one record: its own URI, DOI, harvest GUID,
    ``dct:identifier`` and ``uri``/alternate identifiers from harvesting."""
    from ckanext.dcat.utils import dataset_uri
    from ckanext.rewi_schemas.dcat.profiles import get_value

    out: List[Dict[str, str]] = []

    def add(scheme, value):
        value = str(value or '').strip()
        if value and value != 'None' and \
                {'scheme': scheme, 'value': value} not in out:
            out.append({'scheme': scheme, 'value': value})

    add('uri', dataset_uri(pkg_dict))
    for key in IDENTIFIER_KEYS:
        value = get_value(pkg_dict, key)
        if key == 'doi':
            value = derive.doi_in(value)
        add(key, value)
    for key in LIST_IDENTIFIER_KEYS:
        for value in harvest.as_list(get_value(pkg_dict, key)):
            add(key, value)
    for entry in list(out):
        doi = derive.doi_in(entry['value'])
        if doi:
            add('doi', doi)
    return out[:MAX_IDENTIFIERS]


def _local_target(value: str) -> Optional[str]:
    """A package id when ``value`` is one of this portal's record URIs."""
    match = crosswalk.get().match_uri(value, base_uri())
    if not match or match[0] == 'package_type':
        return None
    pkg = model.Package.get(match[1])
    return pkg.id if pkg is not None else None


def _candidates(identifiers: List[Dict[str, str]]):
    """{lower-cased stored spelling: the identifier entry it stands for}."""
    spellings = {}
    for entry in identifiers:
        values = [entry['value']]
        if entry['scheme'] == 'doi':
            values = _doi_variants(entry['value'])
        for value in values:
            for variant in (value, value.rstrip('/')):
                spellings.setdefault(variant.lower(), entry)
    return spellings


def find_matches(package_id: str, identifiers: List[Dict[str, str]]
                 ) -> Dict[str, List[Dict[str, str]]]:
    """{package id: [identifier entries it shares]} for other records."""
    from sqlalchemy import func, or_

    matches: Dict[str, List[Dict[str, str]]] = {}

    def note(pid, entry):
        if pid and pid != package_id:
            bucket = matches.setdefault(pid, [])
            if entry not in bucket:
                bucket.append(entry)

    for entry in identifiers:
        note(_local_target(entry['value']), entry)

    spellings = _candidates(identifiers)
    if not spellings:
        return matches
    query = (
        model.Session.query(model.PackageExtra.package_id,
                            model.PackageExtra.key, model.PackageExtra.value)
        .join(model.Package, model.Package.id == model.PackageExtra.package_id)
        .filter(model.Package.state == 'active')
        .filter(model.PackageExtra.state == 'active')
    )
    exact = query.filter(model.PackageExtra.key.in_(IDENTIFIER_KEYS)).filter(
        func.lower(func.rtrim(model.PackageExtra.value, '/')).in_(
            list(spellings)))
    for pid, _key, value in exact:
        note(pid, spellings.get(value.lower().rstrip('/'))
             or spellings.get(value.lower()))
    likes = [model.PackageExtra.value.ilike('%"{}"%'.format(
        s.replace('%', r'\%').replace('_', r'\_'))) for s in spellings]
    listed = query.filter(model.PackageExtra.key.in_(LIST_IDENTIFIER_KEYS)
                          ).filter(or_(*likes))
    for pid, _key, value in listed:
        for item in harvest.as_list(value):
            entry = spellings.get(item.lower().rstrip('/'))
            if entry:
                note(pid, entry)
    return matches


def _summary(pkg) -> Dict[str, Any]:
    extras = pkg.extras
    return {
        'id': pkg.id,
        'name': pkg.name,
        'title': pkg.title,
        'type': pkg.type,
        'owner_org': pkg.owner_org,
        'harvested': bool(extras.get('rewi_harvest_source')),
        'harvest_source': extras.get('rewi_harvest_source') or None,
        'doi': derive.doi_in(extras.get('doi')),
    }


@tk.side_effect_free
def rewi_crosswalk_show(context, data_dict):
    """Local datasets and papers sharing a DOI or identifier with a record.

    Typical use: given a harvested record, find the REWI dataset or paper
    it duplicates (and the reverse: given a local record, find harvested
    copies of it, which carry our URI as their GUID).

    :param package_id: id or name of the record (``id`` also accepted)
    :returns: ``{'package_id', 'identifiers': [{scheme, value}],
        'matches': [{id, name, title, type, owner_org, harvested,
        harvest_source, doi, matched_on: [{scheme, value}]}]}``. Records the
        caller may not see are left out.
    """
    package_id = data_dict.get('package_id') or data_dict.get('id')
    if not package_id:
        raise tk.ValidationError({'package_id': ['Missing value']})
    tk.check_access('rewi_crosswalk_show', context, {'id': package_id})
    pkg_dict = tk.get_action('package_show')(
        dict(context, for_view=False), {'id': package_id})
    identifiers = record_identifiers(pkg_dict)
    results = []
    for pid, shared in find_matches(pkg_dict['id'], identifiers).items():
        try:
            tk.check_access('package_show', dict(context), {'id': pid})
        except (tk.NotAuthorized, tk.ObjectNotFound):
            continue
        pkg = model.Package.get(pid)
        if pkg is None or pkg.state != 'active':
            continue
        summary = _summary(pkg)
        summary['matched_on'] = shared
        results.append(summary)
    results.sort(key=lambda r: (r['type'] != 'paper', r['harvested'],
                                r['name']))
    return {'package_id': pkg_dict['id'], 'identifiers': identifiers,
            'matches': results}
