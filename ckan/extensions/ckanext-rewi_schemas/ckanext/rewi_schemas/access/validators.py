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
from typing import Any, Optional

import ckan.authz as authz
import ckan.model as model
from ckan.lib.navl.dictization_functions import Invalid, missing
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import audit
from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access import geo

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
    are hidden; PUBLIC and META-ONLY metadata stay discoverable (R2)."""
    tier = _value(data, key)
    if tier is None:
        return
    remember_previous(data, context)
    data[PRIVATE_KEY] = tier == cfg.PRIVATE


def _is_user_dataset(data) -> bool:
    """Projects and papers publish metadata (a paper keeps its article's
    own licence); R21's licence rule is about data."""
    return _value(data, TYPE_KEY) in (None, 'dataset')


def rewi_tier_license(key, data, errors, context):
    """PUBLIC requires CC BY 4.0 (R21's "CC-A"; configurable as
    ``rewi.access.public_license_id``); META-ONLY defaults to
    ``rewi-restricted-grant``; PRIVATE is free.

    An unset licence (or the META-ONLY default left over from a tier change)
    is filled in rather than refused. Harvested records keep the source's
    licence (architecture.md 9): we republish only their metadata.
    """
    tier = _value(data, key)
    if tier is None or _value(data, HARVEST_KEY) is not None:
        return
    if not _is_user_dataset(data):
        return
    current = _value(data, LICENSE_KEY)
    if tier == cfg.PUBLIC:
        required = cfg.public_license_id()
        if current in UNSET_LICENSES or current == cfg.meta_only_license_id():
            data[LICENSE_KEY] = required
        elif current != required:
            _error(errors, LICENSE_KEY, toolkit._(
                'Public data must be licensed under CC BY 4.0 ({}). Choose '
                'another access level to use a different licence.'
            ).format(required))
    elif tier == cfg.META_ONLY and current in UNSET_LICENSES:
        data[LICENSE_KEY] = cfg.meta_only_license_id()


def rewi_aggregate_default(key, data, errors, context):
    """PUBLIC data always feed aggregates and models; META-ONLY and PRIVATE
    only when the owner opts in (client question 3, default opt-in).
    ``boolean_validator`` runs next."""
    tier = _value(data, TIER_KEY)
    if tier == cfg.PUBLIC:
        data[key] = True
    elif _blank(data.get(key)):
        data[key] = False


def _source_geometry(data, context) -> Optional[Any]:
    """The owner's exact geometry for this save.

    ``spatial`` on the form (and in package_show for members) holds the
    *generalised* area once a dataset has been saved, so an unchanged
    ``spatial`` must not be generalised again: the stored exact geometry is
    used instead. A changed ``spatial`` (the owner drew a new area, or the
    Warehouse wrote the data's extent) is the new exact geometry.
    """
    incoming = _value(data, SPATIAL_KEY)
    incoming_exact = _value(data, EXACT_KEY)
    pkg = _existing_package(data, context)
    extras = (pkg.extras or {}) if pkg is not None else {}
    if incoming is not None and not geo.same_geometry(
            incoming, extras.get('spatial')):
        return incoming
    if incoming_exact is not None:
        return incoming_exact
    if incoming is not None:
        return extras.get(cfg.EXACT_FIELD) or incoming
    return None


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return json.dumps(json.loads(value))
    return json.dumps(value)


def rewi_generalize_spatial(key, data, errors, context):
    """Keep the owner's geometry in ``rewi_spatial_exact`` and publish only
    its county or state envelope in ``spatial`` (architecture.md 6.6).

    Runs on ``rewi_location_precision``. ``exact`` is allowed only for
    PUBLIC data. Solr, DCAT and the coverage map only ever see ``spatial``;
    ``rewi_spatial_exact`` is stripped for non-members on show and never
    indexed.
    """
    precision = _value(data, key)
    if precision is None:
        return
    tier = _value(data, TIER_KEY)
    if precision == 'exact' and tier not in (cfg.PUBLIC, None):
        _error(errors, key, toolkit._(
            'Exact locations can only be shown for public data. Choose '
            'county or state precision.'))
        return
    try:
        source = _source_geometry(data, context)
        if source is None:
            data[SPATIAL_KEY] = missing
            data[EXACT_KEY] = missing
            return
        generalised = geo.generalize(source, precision)
        exact_text = _as_text(source)
    except (geo.GeometryError, ValueError, TypeError) as exc:
        _error(errors, SPATIAL_KEY, toolkit._(
            'Study area must be a GeoJSON geometry in WGS84 '
            'longitude/latitude: {}').format(exc))
        return
    data[EXACT_KEY] = exact_text
    data[SPATIAL_KEY] = json.dumps(generalised)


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
        'Metadata-only and private datasets must hold uploaded files: a '
        'link cannot be access-controlled. Upload the file instead, or make '
        'the dataset public.'))


def get_validators():
    return {
        'rewi_tier_to_private': rewi_tier_to_private,
        'rewi_tier_license': rewi_tier_license,
        'rewi_aggregate_default': rewi_aggregate_default,
        'rewi_generalize_spatial': rewi_generalize_spatial,
        'rewi_require_upload_for_restricted':
            rewi_require_upload_for_restricted,
    }
