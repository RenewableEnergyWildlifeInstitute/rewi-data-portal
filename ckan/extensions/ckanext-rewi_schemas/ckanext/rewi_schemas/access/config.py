# encoding: utf-8
"""Names and settings shared by every rewi_access module.

The option values are declared (with their defaults) in
``plugin.RewiAccessPlugin.declare_config_options`` and set in
``ckan/config/ckan.ini.d/20-access.ini``. Reading them through these small
functions keeps the defaults in one place and lets the pure-Python tests run
without a CKAN config.
"""
from typing import Any, Dict, List, Optional

#: ``rewi_access_tier`` values (R21).
PUBLIC = 'public'
META_ONLY = 'meta_only'
PRIVATE = 'private'
TIERS = (PUBLIC, META_ONLY, PRIVATE)
#: The conservative default for records that have no tier (architecture.md
#: 6.1): metadata stays visible, files need a grant.
DEFAULT_TIER = META_ONLY

TIER_FIELD = 'rewi_access_tier'
AGGREGATE_FIELD = 'rewi_allow_aggregate_use'
TYPE_FIELD = 'rewi_package_type'
#: Facility registers (sysadmin-made reference data) are always contributed
#: to the Evidence Warehouse (architecture.md 6.7).
FACILITY_PACKAGE_TYPE = 'rewi_facility_v1'
#: Context key: the top-level keys a chained ``package_patch`` was sent, so
#: ``rewi_aggregate_default`` can tell a sent value from one package_patch
#: copied from the stored dataset (access/actions.py).
SENT_KEYS_CONTEXT = 'rewi_sent_keys'
HARVEST_FIELD = 'rewi_harvest_source'
EXACT_FIELD = 'rewi_spatial_exact'
PRECISION_FIELD = 'rewi_location_precision'
#: Where a study area came from: upload, drawn, data (the Warehouse) or
#: harvest. Decides only whether write_back may replace it.
SOURCE_FIELD = 'rewi_spatial_source'
#: Plain-text names of the places the public study area stands for.
PLACES_FIELD = 'rewi_spatial_places'
#: The owner confirmed showing an exact shape although the dataset's
#: project also has datasets that are not public (study_area.py).
EXACT_CONFIRMED_FIELD = 'rewi_spatial_confirmed'
#: The dataset field linking a dataset to its research project.
PROJECT_FIELD = 'research_project'

#: CKAN role names and their REWI labels (R22). The msgids are untouched, so
#: "Member" is not renamed anywhere else on the site.
ROLE_LABELS = {
    'admin': 'Administrator',
    'editor': 'Data Manager',
    'member': 'Viewer',
}

#: Download-event channels (architecture.md 6.5).
CHANNELS = ('filestore', 'redirect', 'datastore', 'datastore_dump')

DEFAULTS = {
    'rewi.access.default_grant_days': 90,
    'rewi.access.max_grant_days': 365,
    'rewi.access.request_expiry_days': 30,
    'rewi.access.reminder_days': 7,
    # Owners are reminded this many days before an embargo ends (ckan
    # rewi-access lift-embargoes, architecture.md 6.7).
    'rewi.access.embargo_reminder_days': 14,
    # Client decision 2026-12-11 (replacing 2026-12-08's CC BY 4.0 or
    # CC0): each tier has exactly one licence, set from the tier. PUBLIC
    # data are CC BY-SA 4.0, META-ONLY data are owner-managed (files by
    # grant), PRIVATE data are hidden.
    'rewi.access.public_license_id': 'cc-by-sa',
    'rewi.access.public_license_ids': 'cc-by-sa',
    'rewi.access.meta_only_license_id': 'rewi-restricted-grant',
    'rewi.access.private_license_id': 'rewi-hidden',
    'rewi.governance.allow_activity_purge': False,
    'rewi.access.search_extra_fields': '',
    # Email verification of self-registered accounts (verification.py).
    'rewi.access.email_verification': True,
    'rewi.access.verification_hours': 48,
    # Dataset comments (comments.py).
    'rewi.comments.package_types': 'dataset',
    'rewi.comments.auto_approve_after': 3,
    'rewi.comments.max_per_hour': 10,
    'rewi.comments.max_length': 5000,
    # Study area maps (study_area.py, rewi-map.js): the street map under
    # the Census outlines (client decision 2026-11-20: on by default). An
    # empty value in an ini file turns it off (no third-party requests).
    'rewi.study_area.tiles_url': 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    'rewi.study_area.tiles_attribution':
        '&copy; <a href="https://www.openstreetmap.org/copyright">'
        'OpenStreetMap</a> contributors',
    'rewi.study_area.tiles_max_zoom': 9,
    # REWI's sensitive-taxa list (sensitive_taxa.py). Empty: the copy
    # vendored from the standards with the solar observational package type.
    'rewi.sensitive_taxa.path': '',
}

#: Tiles are never requested above this zoom (about 300 m per pixel), so a
#: tile server cannot follow a member or grantee zooming into an exact
#: site (security review M4), whatever the configuration says.
TILES_MAX_ZOOM_CEILING = 9

#: Roles a membership request may ask for. Administrator is only ever given
#: by an existing Administrator's choice on approval (R27).
REQUESTABLE_ROLES = ('member', 'editor')
ROLES = ('admin', 'editor', 'member')


def _get(key: str) -> Any:
    try:
        from ckan.plugins import toolkit
        value = toolkit.config.get(key)
    except Exception:  # no CKAN config (pure-Python tests)
        value = None
    return DEFAULTS[key] if value in (None, '') else value


def _int(key: str) -> int:
    try:
        return int(_get(key))
    except (TypeError, ValueError):
        return int(DEFAULTS[key])


def default_grant_days() -> int:
    return _int('rewi.access.default_grant_days')


def max_grant_days() -> int:
    return _int('rewi.access.max_grant_days')


def request_expiry_days() -> int:
    return _int('rewi.access.request_expiry_days')


def reminder_days() -> int:
    return _int('rewi.access.reminder_days')


def embargo_reminder_days() -> int:
    return _int('rewi.access.embargo_reminder_days')


def public_license_id() -> str:
    return str(_get('rewi.access.public_license_id'))


def public_license_ids() -> List[str]:
    """Licences a PUBLIC dataset may use; the default
    (:func:`public_license_id`) first, and always allowed."""
    value = _get('rewi.access.public_license_ids')
    names = value if isinstance(value, (list, tuple)) else \
        str(value or '').split()
    out = [public_license_id()]
    out.extend(n for n in names if n and n not in out)
    return out


def meta_only_license_id() -> str:
    return str(_get('rewi.access.meta_only_license_id'))


def private_license_id() -> str:
    return str(_get('rewi.access.private_license_id'))


def license_for_tier(tier: Optional[str]) -> Optional[str]:
    """The one licence a dataset of this tier carries (client decision
    2026-12-11), or None for an unknown tier."""
    return {PUBLIC: public_license_id(), META_ONLY: meta_only_license_id(),
            PRIVATE: private_license_id()}.get(tier or '')


def tier_licenses() -> List[str]:
    """Every licence a person can give a dataset: one per tier."""
    return [public_license_id(), meta_only_license_id(),
            private_license_id()]


def aggregate_use_forced(tier: Optional[str],
                         package_type: Optional[str] = None) -> bool:
    """Whether a dataset is contributed to the Evidence Warehouse whatever
    its owner chose: every Public dataset, and facility registers, which
    are reference data every contribution is matched against
    (architecture.md 6.7, client decision 2026-12-14)."""
    return tier == PUBLIC or package_type == FACILITY_PACKAGE_TYPE


def aggregate_use_for(tier: Optional[str], opted_in: Any,
                      package_type: Optional[str] = None) -> bool:
    """Whether a dataset is contributed to the Evidence Warehouse
    (``rewi_allow_aggregate_use``, "Contribute to the Evidence Warehouse";
    client decision 2026-12-14, architecture.md 6.7): forced for Public
    data and facility registers (:func:`aggregate_use_forced`), otherwise
    the owner's choice, for Restricted Access and Private data alike."""
    if aggregate_use_forced(tier, package_type):
        return True
    return opted_in is True or str(opted_in).lower() in (
        'true', 't', 'yes', 'y', '1', 'on')


def search_extra_fields() -> set:
    """Extra Solr fields non-sysadmins may request through ``fl`` and
    ``facet.field`` (space-separated), for index keys added by future
    plugins. Never list ``res_url``, ``data_dict``, ``validated_data_dict``
    or ``rewi_spatial_exact``: those are what the whitelist protects."""
    value = _get('rewi.access.search_extra_fields')
    if isinstance(value, (list, tuple)):
        names = value
    else:
        names = str(value or '').split()
    forbidden = {'res_url', 'urls', 'data_dict', 'validated_data_dict',
                 EXACT_FIELD, 'extras_' + EXACT_FIELD}
    return {n for n in names if n not in forbidden}


def allow_activity_purge() -> bool:
    value = _get('rewi.governance.allow_activity_purge')
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('true', '1', 'yes', 'on')


def comment_package_types() -> List[str]:
    """Dataset types whose pages have a discussion (comments.py)."""
    value = _get('rewi.comments.package_types')
    if isinstance(value, str):
        value = value.split()
    return [str(v) for v in value or ()]


def comment_auto_approve_after() -> int:
    return _int('rewi.comments.auto_approve_after')


def comment_max_per_hour() -> int:
    return _int('rewi.comments.max_per_hour')


def comment_max_length() -> int:
    return _int('rewi.comments.max_length')


def _tiles_url() -> str:
    """rewi.study_area.tiles_url, where a value set but empty means off
    (the generic _get would fall back to the default)."""
    try:
        from ckan.plugins import toolkit
        config = toolkit.config
        if 'rewi.study_area.tiles_url' in config:
            return str(config.get('rewi.study_area.tiles_url') or '').strip()
    except Exception:  # no CKAN config (pure-Python tests)
        pass
    return str(_get('rewi.study_area.tiles_url') or '').strip()


def study_area_tiles() -> Optional[Dict[str, Any]]:
    """The optional tile basemap of the study area maps, or None.

    ``rewi.study_area.tiles_url`` must be an https URL template with
    ``{z}``, ``{x}`` and ``{y}`` (``{s}`` allowed); anything else switches
    tiles off rather than failing the page."""
    url = _tiles_url()
    if not url.startswith('https://') or not all(
            part in url for part in ('{z}', '{x}', '{y}')):
        return None
    try:
        max_zoom = int(_get('rewi.study_area.tiles_max_zoom'))
    except (TypeError, ValueError):
        max_zoom = TILES_MAX_ZOOM_CEILING
    return {
        'url': url,
        'attribution': str(_get('rewi.study_area.tiles_attribution') or ''),
        'maxZoom': max(1, min(max_zoom, TILES_MAX_ZOOM_CEILING)),
    }


def email_verification() -> bool:
    from ckan.common import asbool
    return asbool(_get('rewi.access.email_verification'))


def verification_hours() -> int:
    try:
        return max(1, int(_get('rewi.access.verification_hours')))
    except (TypeError, ValueError):
        return DEFAULTS['rewi.access.verification_hours']
