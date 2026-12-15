# encoding: utf-8
"""Validators for access tiers, licences, aggregate use and location
privacy (architecture.md 6.1, 6.4 E13, 6.6; R1, R21).

Registered through IValidators and named in ``schemas/rewi_dataset.json``
and ``schemas/rewi_presets.json``. navl runs top-level fields in
alphabetical order, so by the time ``rewi_access_tier`` is validated the
``license_id`` and ``private`` values exist and can be set, and
``rewi_allow_aggregate_use`` and ``rewi_location_precision`` (which come
later) can read the validated tier.
"""
import json
from typing import Any, Optional, Tuple

import ckan.authz as authz
import ckan.model as model
from ckan.lib.navl.dictization_functions import (Invalid, StopOnError,
                                                 missing)
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import consent
from ckanext.rewi_schemas.access import embargo
from ckanext.rewi_schemas.access import geo
from ckanext.rewi_schemas.access import sensitive_taxa

TIER_KEY = (cfg.TIER_FIELD,)
LICENSE_KEY = ('license_id',)
PRIVATE_KEY = ('private',)
HARVEST_KEY = (cfg.HARVEST_FIELD,)
TYPE_KEY = ('type',)
SPATIAL_KEY = ('spatial',)
EXACT_KEY = (cfg.EXACT_FIELD,)

#: Licence values that mean "nobody chose one".
UNSET_LICENSES = (None, '', 'notspecified')


def _blank(value: Any) -> bool:
    return value is missing or value is None or value == ''


def _value(data, key) -> Optional[Any]:
    value = data.get(key)
    return None if _blank(value) else value


def _error(errors, key, message: str) -> None:
    errors.setdefault(key, []).append(message)


def _existing_package(data, context) -> Optional[model.Package]:
    """The stored dataset being updated (its state *before* this update),
    or None on create."""
    pkg_id = _value(data, ('id',))
    if pkg_id is None:
        return None
    pkg = context.get('package')
    if isinstance(pkg, model.Package) and pkg_id in (pkg.id, pkg.name):
        return pkg
    return model.Package.get(pkg_id)


def remember_previous(data, context) -> None:
    """Leave the dataset's pre-update tier, aggregate use, type and
    visibility in the context, where the ``package_update`` audit subscriber
    (same context object) compares them with the saved values."""
    pkg = _existing_package(data, context)
    if pkg is None:
        return
    context.setdefault(audit.PREVIOUS_KEY, {})[pkg.id] = audit.state_of(pkg)


def rewi_tier_to_private(key, data, errors, context):
    """CKAN's ``private`` flag follows the tier (E1): only PRIVATE datasets
    are hidden; PUBLIC and META-ONLY metadata stay discoverable (R2).
    Datasets, projects and papers of a hidden organization
    (hidden_orgs.py) must be PRIVATE."""
    tier = _value(data, key)
    if tier is None:
        return
    remember_previous(data, context)
    data[PRIVATE_KEY] = tier == cfg.PRIVATE
    if tier != cfg.PRIVATE:
        from ckanext.rewi_schemas.access import hidden_orgs
        if hidden_orgs.is_hidden(_value(data, ('owner_org',))):
            _error(errors, key, toolkit._(
                'The owning organization is hidden, so everything it owns '
                'must be Private: anything else would show its name.'))


def _is_user_dataset(data) -> bool:
    """Projects and papers publish metadata (a paper keeps its article's
    own licence); R21's licence rule is about data."""
    return _value(data, TYPE_KEY) in (None, 'dataset')


def _license_titles(license_ids) -> str:
    """"Creative Commons Attribution 4.0 (CC BY 4.0) or ..." for a
    message, from CKAN's licence register (the ids where it has none)."""
    try:
        register = model.Package.get_license_register()
    except Exception:  # no licence register (pure-Python tests)
        register = {}
    titles = []
    for license_id in license_ids:
        lic = register.get(license_id)
        titles.append(getattr(lic, 'title', None) or license_id)
    if len(titles) < 2:
        return ''.join(titles)
    return '{} {} {}'.format(', '.join(titles[:-1]), toolkit._('or'),
                             titles[-1])


def rewi_tier_license(key, data, errors, context):
    """Each tier carries exactly one licence, set from the tier (client
    decision 2026-12-11; the form has one "Access & license" choice):
    PUBLIC is CC BY-SA 4.0 (``rewi.access.public_license_id``), META-ONLY
    is owner-managed with files by grant (``meta_only_license_id``),
    PRIVATE is hidden (``private_license_id``).

    A PUBLIC save that names another licence than
    ``rewi.access.public_license_ids`` allows is refused rather than
    silently relicensed; every other value is replaced by the tier's
    licence. Harvested records keep the source's licence (architecture.md
    9): we republish only their metadata.
    """
    tier = _value(data, key)
    if tier is None or _value(data, HARVEST_KEY) is not None:
        return
    if not _is_user_dataset(data):
        return
    current = _value(data, LICENSE_KEY)
    if tier == cfg.PUBLIC:
        allowed = cfg.public_license_ids()
        if current in allowed:
            return
        if current not in UNSET_LICENSES and current not in \
                cfg.tier_licenses():
            _error(errors, LICENSE_KEY, toolkit._(
                'Public data must be licensed under {}. Choose another '
                'access level to use a different licence.'
            ).format(_license_titles(allowed)))
            return
    target = cfg.license_for_tier(tier)
    if target:
        data[LICENSE_KEY] = target


PACKAGE_TYPE_KEY = ('rewi_package_type',)


def rewi_tier_protected_fields(key, data, errors, context):
    """PUBLIC is refused for a data-package type whose Table Schemas mark
    columns ``rewi:sensitive`` or ``rewi:generalize`` (for example the EIA
    plant code and exact plot coordinates of REWI Observational surveys): the
    portal cannot yet withhold or round single columns, so PUBLIC would
    publish them as uploaded. Types without such columns are unaffected.

    The type comes from this save, or from the stored dataset when the save
    does not carry it.
    """
    if _value(data, key) != cfg.PUBLIC or _value(data, HARVEST_KEY) is not None:
        return
    if not _is_user_dataset(data):
        return
    type_key = _value(data, PACKAGE_TYPE_KEY)
    if type_key is None:
        pkg = _existing_package(data, context)
        type_key = pkg.extras.get('rewi_package_type') if pkg else None
    from ckanext.rewi_schemas import registry
    ptype = registry.get_type(type_key)
    if ptype is None or not ptype.protected_fields:
        return
    columns = ', '.join('{}.{}'.format(role, field)
                        for role, field in ptype.protected_fields[:4])
    if len(ptype.protected_fields) > 4:
        columns += ', ...'
    _error(errors, key, toolkit._(
        '{} data cannot be Public yet: some columns ({}) must be withheld or '
        'generalized before publication, and the portal cannot do that yet. '
        'Choose Restricted Access or Private.').format(ptype.title, columns))


def _key_sent(key, data, context) -> bool:
    """Whether this save's caller sent ``key``. A chained package_patch
    records the keys it was sent (``cfg.SENT_KEYS_CONTEXT``), because it
    hands package_update the stored dataset merged with them; any other
    save sends exactly what ``data`` holds."""
    sent = context.get(cfg.SENT_KEYS_CONTEXT)
    if sent is not None:
        return key[-1] in sent
    return data.get(key, missing) is not missing


def rewi_aggregate_default(key, data, errors, context):
    """"Contribute to the Evidence Warehouse" (client decision 2026-12-14,
    architecture.md 6.1, 6.7). Forced true for Public data and facility
    registers; otherwise the owner's choice, default false, for Restricted
    Access and Private data alike. Leaving Public resets it to false unless
    the same save sent it, so a dataset never stays contributed by
    accident. ``boolean_validator`` runs next."""
    tier = _value(data, TIER_KEY)
    if cfg.aggregate_use_forced(tier, _value(data, (cfg.TYPE_FIELD,))):
        data[key] = True
        return
    if not _key_sent(key, data, context):
        pkg = _existing_package(data, context)
        if pkg is not None and \
                (pkg.extras or {}).get(cfg.TIER_FIELD) == cfg.PUBLIC:
            data[key] = False
            return
    if _blank(data.get(key)):
        data[key] = False
        return
    if consent.given(data.get(key)):
        _require_consent(key, data, errors, context)


def _require_consent(key, data, errors, context) -> None:
    """Turning contribution on needs the consent statement (client
    decision 2026-12-15, access/consent.py). Not asked again for a dataset
    that already contributes by its owner's choice, nor for pipeline writes
    and harvested records. Runs before ``rewi_contribution_consent`` is
    validated (alphabetical order), so its raw value is read here."""
    if _automatic(data, context):
        return
    pkg = _existing_package(data, context)
    if pkg is not None and consent.contributes_by_choice(pkg.extras):
        return
    if consent.given(data.get(CONSENT_KEY)):
        return
    _error(errors, CONSENT_KEY, toolkit._(
        'To contribute this dataset to the Evidence Warehouse, confirm: '
        '"{}"').format(toolkit._(consent.STATEMENT)))


CONSENT_KEY = (consent.FIELD,)


def rewi_contribution_consent_check(key, data, errors, context):
    """The consent checkbox is read by ``rewi_aggregate_default`` and
    never stored on the dataset (it is recorded in the audit trail)."""
    data.pop(key, None)
    raise StopOnError


SOURCE_KEY = (cfg.SOURCE_FIELD,)
CONFIRMED_KEY = (cfg.EXACT_CONFIRMED_FIELD,)
PROJECT_KEY = (cfg.PROJECT_FIELD,)
TRUE_VALUES = (True, 'true', 'True', 'on', '1', 'yes')
PLACES_KEY = (cfg.PLACES_FIELD,)
#: Study area sources a person may give (the form's upload/draw/paste, or
#: "use the area from my data" with an empty area). ``data`` with an area
#: and ``harvest`` are set only by the pipeline and the harvester.
USER_SOURCES = ('upload', 'drawn')


def _source_geometry(data, context) -> Tuple[Optional[Any], bool]:
    """(the owner's exact geometry for this save, whether it is new).

    ``spatial`` on the form (and in package_show for members) may hold the
    *generalised* area, or the stored exact area when the study area widget
    shows members their own shape. Either one unchanged must not be taken
    as a new area: the stored exact geometry is used instead. Anything else
    in ``spatial`` (the owner gave a new area, or the Warehouse wrote the
    data's extent) is the new exact geometry.
    """
    incoming = _value(data, SPATIAL_KEY)
    incoming_exact = _value(data, EXACT_KEY)
    pkg = _existing_package(data, context)
    extras = (pkg.extras or {}) if pkg is not None else {}
    stored_exact = extras.get(cfg.EXACT_FIELD)
    if incoming is not None:
        unchanged = geo.same_geometry(incoming, extras.get('spatial')) or (
            stored_exact is not None and geo.same_geometry(incoming,
                                                           stored_exact))
        if not unchanged:
            return incoming, True
    if incoming_exact is not None:
        return incoming_exact, not (stored_exact is not None and
                                    geo.same_geometry(incoming_exact,
                                                      stored_exact))
    if incoming is not None:
        return stored_exact or incoming, False
    return None, False


def _spatial_source(data, context, is_new: bool, has_area: bool
                    ) -> Optional[str]:
    """``rewi_spatial_source`` for this save (security review S8).

    It only decides whether the Warehouse may overwrite the area with the
    data's extent (``write_back``); it never gates privacy. A person can
    say ``upload`` or ``drawn`` for an area they give, or ``data`` to hand
    the area back to the Warehouse (with an empty area). ``data`` with an
    area, and ``harvest``, come only from the pipeline and the harvester.
    """
    given = _value(data, SOURCE_KEY)
    internal = bool(context.get('rewi_internal'))
    pkg = _existing_package(data, context)
    extras = (pkg.extras or {}) if pkg is not None else {}
    if not has_area:
        return 'data' if given == 'data' else None
    if internal and given in ('data', 'harvest'):
        return given
    if not is_new:
        stored = extras.get(cfg.SOURCE_FIELD)
        if stored:
            return stored
        # Saved before this field existed: Warehouse datasets keep
        # following their data (reclean-spatial backfills the rest).
        if extras.get('rewi_warehouse_load_id'):
            return 'data'
    if internal and _value(data, HARVEST_KEY) is not None:
        return 'harvest'
    return given if given in USER_SOURCES else 'upload'


def _set_confirmed(data, value) -> None:
    """Only datasets have the field (projects never use ``exact``)."""
    if CONFIRMED_KEY in data:
        data[CONFIRMED_KEY] = value


def _exact_allowed(key, data, errors, context, precision) -> bool:
    """``exact`` for a dataset whose research project also has datasets
    that are not public needs ``rewi_spatial_confirmed`` (client decision
    2026-11-20, option 2; security review S5): the exact shape could
    reveal those datasets' sites. The confirmation is stored, so later
    saves do not ask again; choosing county or state clears it. Pipeline
    and harvest writes are not asked."""
    from ckanext.rewi_schemas.access import study_area
    if precision != 'exact':
        _set_confirmed(data, missing)
        return True
    given = data.get(CONFIRMED_KEY)
    confirmed = given in TRUE_VALUES
    if not confirmed and _blank(given):
        pkg = _existing_package(data, context)
        extras = (pkg.extras or {}) if pkg is not None else {}
        confirmed = extras.get(cfg.EXACT_CONFIRMED_FIELD) in TRUE_VALUES \
            and extras.get(cfg.PRECISION_FIELD) == 'exact'
    if confirmed:
        _set_confirmed(data, 'true')
        return True
    _set_confirmed(data, missing)
    if context.get('rewi_internal') or _value(data, HARVEST_KEY) is not None:
        return True
    own = _value(data, ('id',))
    pkg = _existing_package(data, context)
    if study_area.project_has_restricted(_value(data, PROJECT_KEY),
                                         pkg.id if pkg is not None else own):
        _error(errors, key, toolkit._(
            'This dataset\'s research project also has datasets that are '
            'not Public, and an exact shape shown to everyone could reveal '
            'their sites. Tick "I understand" under the study area to '
            'show it anyway, or choose county or state.'))
        return False
    return True


TAXA_KEY = ('rewi_taxa',)
NOTES_KEY = ('rewi_derived_notes',)


def _automatic(data, context) -> bool:
    """A pipeline write (derivation, the Warehouse write-back) or a
    harvest: nobody is there to read a validation error."""
    return bool(context.get('rewi_internal')) or \
        _value(data, HARVEST_KEY) is not None


def _taxa(data) -> list:
    """This save's ``rewi_taxa``, typed or derived from data. navl
    validates ``rewi_taxa`` after ``rewi_location_precision``
    (alphabetical), so the raw value is converted here: a list, a JSON
    list or one name (study-area-plan.md S7)."""
    from ckanext.rewi_schemas.packages import derive
    return derive.list_values(derive.TAXA, data.get(TAXA_KEY))


def _notes_extra_index(data) -> Optional[int]:
    """The flattened ``extras`` index holding ``rewi_derived_notes``, if
    scheming's ``convert_to_extras`` already moved it there."""
    for k, value in data.items():
        if (len(k) == 3 and k[0] == 'extras' and k[2] == 'key'
                and value == NOTES_KEY[0]):
            return k[1]
    return None


def _set_sensitive_note(data, kind: Optional[str], values=()) -> None:
    """Replace the owner-only sensitive-taxon note in ``rewi_derived_notes``
    or remove it when ``kind`` is None.

    That field is validated before this one, and scheming's
    ``convert_to_extras`` has then copied it into the flattened
    ``extras`` (or, with no notes yet, ``ignore_missing`` dropped it), so
    the stored value is changed there; the extras' own validators run
    later (navl validates by key depth).
    """
    from ckanext.rewi_schemas.packages import derive
    index = _notes_extra_index(data)
    current = data.get(('extras', index, 'value')) if index is not None \
        else data.get(NOTES_KEY)
    if _blank(current):
        current = None
    notes = derive.notes_of({derive.NOTES_FIELD: current})
    kinds = (derive.SENSITIVE_TAXON, derive.SENSITIVE_UNCHECKED)
    kept = [n for n in notes if not (n['field'] == cfg.PRECISION_FIELD
                                     and n.get('kind') in kinds)]
    if kind is not None:
        kept.append(derive.note(cfg.PRECISION_FIELD, kind, values))
    if kept == notes:
        return
    value = json.dumps(kept)
    if index is None:
        indexes = [k[1] for k in data if len(k) > 1 and k[0] == 'extras']
        index = max(indexes) + 1 if indexes else 0
        data[('extras', index, 'key')] = NOTES_KEY[0]
    data[('extras', index, 'value')] = value
    data[NOTES_KEY] = value


def _sensitive_taxa_rule(key, data, errors, context, precision
                         ) -> Optional[str]:
    """No exact study area for a dataset naming a taxon on REWI's
    sensitive-taxa list (sensitive_taxa.py; client decision 2026-12-08).

    A person's save is refused, naming the taxon. Pipeline and harvest
    writes get ``county`` instead, with an owner-only note. Returns the
    precision to use, or None after recording an error. When the list
    cannot be read, exact is unavailable for any dataset that names taxa.
    The note stays while the taxa match, and goes when they no longer do.
    """
    from ckanext.rewi_schemas.packages import derive
    taxa = _taxa(data)
    try:
        found = sensitive_taxa.matches(taxa)
        unchecked = False
    except sensitive_taxa.ListUnavailable:
        found, unchecked = taxa, True
    if not found:
        _set_sensitive_note(data, None)
        return precision
    if precision != 'exact':
        return precision
    if _automatic(data, context):
        data[key] = 'county'
        if unchecked:
            _set_sensitive_note(data, derive.SENSITIVE_UNCHECKED)
        else:
            _set_sensitive_note(data, derive.SENSITIVE_TAXON, found)
        return 'county'
    if unchecked:
        _error(errors, key, toolkit._(
            'Exact shapes are unavailable for now: the list of sensitive '
            'taxa could not be read. Choose County or State.'))
        return None
    shown = ', '.join(found[:3]) + (', ...' if len(found) > 3 else '')
    _error(errors, key, toolkit._(
        'This dataset names {} on REWI\'s list of sensitive taxa, so its '
        'exact study area cannot be shown. Choose County or State.'
    ).format(shown))
    return None


def rewi_generalize_spatial(key, data, errors, context):
    """Keep the owner's cleaned geometry in ``rewi_spatial_exact`` and
    publish only its county or state boxes in ``spatial`` (architecture.md
    6.6, E17).

    Runs on ``rewi_location_precision``, which navl validates before
    ``rewi_spatial_*`` and ``spatial`` (depth, then alphabetical), so every
    limit and the source handling live here. ``exact`` is allowed only for
    PUBLIC data, and never for a dataset naming a sensitive taxon
    (:func:`_sensitive_taxa_rule`). The stored exact geometry is always
    :func:`geo.clean`'s output, never the text given: names, notes and
    other properties in a file are dropped. Solr, DCAT and the maps'
    public layers only ever see ``spatial``; ``rewi_spatial_exact`` is
    stripped on show for everyone but members and grantees and never
    indexed.
    """
    precision = _value(data, key)
    if precision is None:
        return
    tier = _value(data, TIER_KEY)
    if precision == 'exact' and tier not in (cfg.PUBLIC, None):
        _error(errors, key, toolkit._(
            'Exact shapes can only be shown for Public data. Choose '
            'county or state.'))
        return
    if _is_user_dataset(data):
        precision = _sensitive_taxa_rule(key, data, errors, context,
                                         precision)
        if precision is None:
            return
    try:
        source, is_new = _source_geometry(data, context)
        if source is None:
            data[SPATIAL_KEY] = missing
            data[EXACT_KEY] = missing
            data[PLACES_KEY] = missing
            _set_confirmed(data, missing)
            given = _spatial_source(data, context, False, False)
            data[SOURCE_KEY] = given if given else missing
            return
        if not _exact_allowed(key, data, errors, context, precision):
            return
        geom, _warnings = geo.clean(source)
        generalised, places = geo.generalize_with_places(geom, precision)
    except geo.GeometryError as exc:
        _error(errors, SPATIAL_KEY, toolkit._(
            'Study area: {}').format(exc))
        return
    data[EXACT_KEY] = json.dumps(geo.to_geojson(geom))
    data[SPATIAL_KEY] = json.dumps(generalised)
    data[PLACES_KEY] = geo.describe(places, 'state' if precision == 'state'
                                    else 'county') or missing
    data[SOURCE_KEY] = _spatial_source(data, context, is_new, True)


def rewi_precision_default(key, data, errors, context):
    """A blank location precision becomes ``county``, so a record saved
    without one (an older project, an API call) is still generalised."""
    if _blank(data.get(key)):
        data[key] = 'county'


def _is_sysadmin(context) -> bool:
    user = context.get('auth_user_obj')
    if user is not None and getattr(user, 'sysadmin', False):
        return True
    return bool(context.get('user')) and authz.is_sysadmin(context['user'])


def rewi_require_upload_for_restricted(key, data, errors, context):
    """META-ONLY and PRIVATE files must be uploads (E13).

    A link to somewhere else cannot be gated: anyone who sees the URL can
    follow it. A sysadmin may still add links by setting
    ``context['rewi_allow_links']`` (e.g. for a mirrored external store that
    enforces its own access control).
    """
    tier = _value(data, TIER_KEY)
    if tier not in (cfg.META_ONLY, cfg.PRIVATE):
        return
    if _value(data, key) is None:
        return
    url_type = _value(data, key[:-1] + ('url_type',))
    if url_type == 'upload':
        return
    if context.get('rewi_allow_links') and _is_sysadmin(context):
        return
    raise Invalid(toolkit._(
        'Restricted Access and Private datasets must hold uploaded files: a '
        'link cannot be access-controlled. Upload the file instead, or make '
        'the dataset Public.'))


EMBARGO_UNTIL_KEY = (embargo.UNTIL_FIELD,)


def rewi_embargo_reason_check(key, data, errors, context):
    """No date, no reason: a reason left behind when the embargo is
    lifted is dropped. Runs before ``rewi_embargo_date_check`` (navl's
    alphabetical order), and scheming has stored the reason by the time
    that runs, so the raw date is read here."""
    raw = data.get(EMBARGO_UNTIL_KEY)
    if _blank(raw) or (isinstance(raw, str) and not raw.strip()):
        data.pop(key, None)
        raise StopOnError


def rewi_embargo_date_check(key, data, errors, context):
    """An embargo date (architecture.md 6.7; client decision 2026-12-14),
    after ``isodate``.

    Setting or changing the date needs a date in the future (the embargo
    ends at 00:00 UTC on it, so today would release it at once). The
    reason is optional (client decision 2026-12-15): a note for colleagues,
    shown with the date and written to the audit trail when given. A date that is kept as stored is not checked
    again, so a dataset whose embargo has ended can still be saved.
    Clearing the date lifts the embargo (``rewi_embargo_reason_check``
    drops the reason). Harvested records and pipeline writes
    (``rewi_internal``) are not checked.
    """
    new = embargo.as_date(_value(data, key))
    if new is None:
        data.pop(key, None)
        raise StopOnError
    if _automatic(data, context):
        return
    pkg = _existing_package(data, context)
    stored = embargo.as_date((pkg.extras or {}).get(embargo.UNTIL_FIELD)) \
        if pkg is not None else None
    if new == stored:
        return
    if new <= embargo.today_utc():
        _error(errors, key, toolkit._(
            'An embargo must end in the future (it ends at 00:00 UTC on '
            'the date). Clear the date to lift the embargo.'))


def get_validators():
    return {
        'rewi_embargo_date_check': rewi_embargo_date_check,
        'rewi_embargo_reason_check': rewi_embargo_reason_check,
        'rewi_tier_to_private': rewi_tier_to_private,
        'rewi_tier_license': rewi_tier_license,
        'rewi_tier_protected_fields': rewi_tier_protected_fields,
        'rewi_aggregate_default': rewi_aggregate_default,
        'rewi_contribution_consent_check': rewi_contribution_consent_check,
        'rewi_generalize_spatial': rewi_generalize_spatial,
        'rewi_precision_default': rewi_precision_default,
        'rewi_require_upload_for_restricted':
            rewi_require_upload_for_restricted,
    }
