# encoding: utf-8
"""The ``rewi_audit`` governance trail (architecture.md 5.4, R12).

Two ways in:

- :func:`write_audit`, called directly by the rewi_* actions, by the
  Warehouse loader (``warehouse.load`` / ``warehouse.fail`` /
  ``warehouse.retract``) and by anything else that changes governance state;
- an ``action_succeeded`` subscription (:func:`get_subscriptions`) for core
  actions that the activity stream does not record: membership changes,
  invitations, and tier / aggregate-use / package-type / embargo changes,
  which activity stores only as whole snapshots.

The same subscription keeps PRIVATE activity snapshots private: when a
dataset becomes private its earlier activities are re-labelled
``member-<org_id>`` synchronously (see :func:`relabel_activities`), and the
nightly ``ckan rewi-access reconcile-activity`` catches anything missed.
"""
import json
import logging
from typing import Any, Dict, Optional

import sqlalchemy as sa

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import config as cfg
from ckanext.rewi_schemas.access.model import Audit, DownloadEvent
from ckanext.rewi_schemas.side_session import side_session

log = logging.getLogger(__name__)

#: Context key where the tier validators leave the values a dataset had
#: before this update, keyed by package id (see validators.remember_previous).
PREVIOUS_KEY = 'rewi_access_previous'

#: Dataset fields whose changes are audited, and the audit action for each.
WATCHED_FIELDS = (
    (cfg.TIER_FIELD, 'dataset.tier_change'),
    (cfg.AGGREGATE_FIELD, 'dataset.aggregate_use_change'),
    (cfg.TYPE_FIELD, 'dataset.package_type_change'),
)


def write_audit(actor_id: Optional[str], action: str,
                object_type: Optional[str], object_id: Optional[str],
                org_id: Optional[str], detail: Optional[Dict[str, Any]] = None,
                commit: bool = True) -> Audit:
    """Append one row to ``rewi_audit`` (shared contract).

    ``detail`` must be JSON-serialisable. ``commit=False`` leaves the row in
    the caller's transaction, so it is written together with the change it
    describes (or not at all).
    """
    row = Audit(actor_id=actor_id, action=action, object_type=object_type,
                object_id=object_id, org_id=org_id,
                detail=_jsonable(detail or {}))
    model.Session.add(row)
    if commit:
        model.Session.commit()
    return row


def _jsonable(detail: Dict[str, Any]) -> Dict[str, Any]:
    """Round-trip through JSON so dates and other objects become strings
    instead of failing the insert."""
    return json.loads(json.dumps(detail, default=str))


def user_id_of(context: Dict[str, Any]) -> Optional[str]:
    """Id of the user an action ran as (None for anonymous or unknown)."""
    user_obj = context.get('auth_user_obj')
    if user_obj is not None and getattr(user_obj, 'id', None):
        return user_obj.id
    name = context.get('user')
    if not name:
        return None
    user = model.User.get(name)
    return user.id if user else None


# -- action_succeeded subscribers --------------------------------------------

def _group(group_id: Optional[str]) -> Optional[model.Group]:
    return model.Group.get(group_id) if group_id else None


def on_member_change(sender: str, **kwargs: Any) -> None:
    """member_create / member_delete: every membership change.

    ``organization_member_create`` and ``_delete`` (and the group variants)
    always delegate to these, so recording them here records every way a
    membership can change exactly once.
    """
    data = kwargs.get('data_dict') or {}
    context = kwargs.get('context') or {}
    group = _group(data.get('id'))
    detail = {
        'group_id': group.id if group else data.get('id'),
        'is_organization': bool(group and group.is_organization),
        'object_type': data.get('object_type'),
        'capacity': data.get('capacity'),
    }
    object_id = data.get('object')
    if data.get('object_type') == 'user' and object_id:
        user = model.User.get(object_id)
        if user is not None:
            object_id = user.id
            detail['user_name'] = user.name
    _safe_write(user_id_of(context), sender, data.get('object_type'),
                object_id, group.id if group and group.is_organization
                else None, detail)


def on_user_invite(sender: str, **kwargs: Any) -> None:
    data = kwargs.get('data_dict') or {}
    context = kwargs.get('context') or {}
    result = kwargs.get('result') or {}
    group = _group(data.get('group_id'))
    _safe_write(user_id_of(context), sender, 'user',
                result.get('id') if isinstance(result, dict) else None,
                group.id if group else None,
                {'email': data.get('email'), 'role': data.get('role'),
                 'group_id': data.get('group_id')})


def on_package_update(sender: str, **kwargs: Any) -> None:
    """Audit tier, aggregate-use and type changes; re-label activities when
    a dataset becomes private.

    ``package_patch`` delegates to ``package_update`` with the same context,
    so subscribing to ``package_update`` alone sees every update once.
    """
    context = kwargs.get('context') or {}
    data = kwargs.get('data_dict') or {}
    result = kwargs.get('result')
    pkg_id = result.get('id') if isinstance(result, dict) else (
        result if isinstance(result, str) else data.get('id'))
    pkg = model.Package.get(pkg_id) if pkg_id else None
    if pkg is None:
        return
    previous = (context.get(PREVIOUS_KEY) or {}).pop(pkg.id, None)
    if previous is None:
        previous = previous_from_activity(pkg.id, pkg.metadata_modified)
    if previous is None:
        return
    # Reload the extras only: a deleted extra (an embargo lifted) lingers
    # in the session's copy of the package. Never expire the whole object:
    # this runs inside resource_create (its package_update) before CKAN
    # stores the upload under ``context['package'].resources[-1].id``, and
    # a reloaded ``resources_all`` has no ORDER BY, so the file would land
    # on whichever resource row Postgres returns last.
    model.Session.expire(pkg, ['_extras'])
    current = state_of(pkg)
    actor = user_id_of(context)
    for field, action in WATCHED_FIELDS:
        old, new = previous.get(field), current.get(field)
        if _norm(old) != _norm(new):
            detail = {'field': field, 'old': old, 'new': new}
            if field == cfg.AGGREGATE_FIELD:
                detail.update(_contribution_detail(context, data, new))
            _safe_write(actor, action, 'package', pkg.id, pkg.owner_org,
                        detail)
    audit_embargo_change(actor, pkg, previous, current)
    became_private = pkg.private and (
        not previous.get('private')
        or previous.get('owner_org') != pkg.owner_org)
    if became_private:
        relabel_activities(pkg.id, pkg.owner_org)


def _contribution_detail(context: Dict[str, Any], data: Dict[str, Any],
                         new: Any) -> Dict[str, Any]:
    """Consent given with a change that turned contribution on
    (access/consent.py; ``rewi_aggregate_default`` refused the save
    without it) and where it was made (e.g. ``via: org_dashboard``, from
    the caller's context), for the audit detail."""
    from ckanext.rewi_schemas.access import consent
    out: Dict[str, Any] = {}
    if consent.given(new) and consent.given(data.get(consent.FIELD)):
        out['consent'] = True
    if context.get(consent.VIA_KEY):
        out['via'] = context[consent.VIA_KEY]
    return out


def on_package_create(sender: str, **kwargs: Any) -> None:
    """A dataset created under embargo: ``dataset.embargo_set``; one created
    contributed with its owner's consent: ``dataset.aggregate_use_change``
    with ``consent: true``."""
    context = kwargs.get('context') or {}
    result = kwargs.get('result')
    pkg_id = result.get('id') if isinstance(result, dict) else (
        result if isinstance(result, str) else None)
    pkg = model.Package.get(pkg_id) if pkg_id else None
    if pkg is None:
        return
    actor = user_id_of(context)
    current = state_of(pkg)
    data = kwargs.get('data_dict') or {}
    new = current.get(cfg.AGGREGATE_FIELD)
    detail = _contribution_detail(context, data, new)
    if detail.get('consent'):
        _safe_write(actor, 'dataset.aggregate_use_change', 'package', pkg.id,
                    pkg.owner_org,
                    dict({'field': cfg.AGGREGATE_FIELD, 'old': None,
                          'new': new}, **detail))
    audit_embargo_change(actor, pkg, {}, current)


def audit_embargo_change(actor: Optional[str], pkg: model.Package,
                         previous: Dict[str, Any],
                         current: Dict[str, Any]) -> None:
    """``dataset.embargo_set`` / ``_extend`` / ``_shorten`` / ``_lift``
    with {old, new, reason} (architecture.md 6.7). The reason is the one
    given with the new date, or, when lifting, the one being lifted."""
    from ckanext.rewi_schemas.access import embargo
    old = previous.get(embargo.UNTIL_FIELD) or None
    new = current.get(embargo.UNTIL_FIELD) or None
    action = embargo.change_action(old, new)
    if action is None:
        return
    reason = previous.get(embargo.REASON_FIELD) if action == embargo.LIFT \
        else current.get(embargo.REASON_FIELD)
    _safe_write(actor, action, 'package', pkg.id, pkg.owner_org,
                {'old': old, 'new': new, 'reason': reason or None})


def on_datastore_search(sender: str, **kwargs: Any) -> None:
    """Log successful datastore reads made over the API or the dump view
    (E6) as download events. Internal calls (no request, ``ignore_auth``)
    and preview pages are not downloads."""
    context = kwargs.get('context') or {}
    data = kwargs.get('data_dict') or {}
    if context.get('ignore_auth'):
        return
    channel = _datastore_channel(data)
    if channel is None:
        return
    resource_id = data.get('resource_id')
    resource = model.Resource.get(resource_id) if resource_id else None
    if resource is None:
        return
    from ckanext.rewi_schemas.access import policy
    user_id = user_id_of(context)
    pkg = resource.package
    grant = None
    if user_id and pkg is not None:
        grant = policy.grant_used(user_id, pkg, resource.id)
    record_download(resource, user_id, channel,
                    grant.id if grant is not None else None)


def _datastore_channel(data: Dict[str, Any]) -> Optional[str]:
    """``datastore`` for API reads, ``datastore_dump`` once per dump.

    The dump view first probes with ``limit=0`` and then reads page after
    page; only the first page is counted (flask ``g`` remembers it for the
    request). Previews (the DataTables endpoint) are not downloads.
    """
    try:
        from flask import g, has_request_context, request
    except ImportError:  # pragma: no cover
        return None
    if not has_request_context():
        return None
    endpoint = request.endpoint or ''
    if str(data.get('limit')) == '0':
        return None
    if endpoint == 'datastore.dump':
        if getattr(g, '_rewi_dump_logged', False):
            return None
        g._rewi_dump_logged = True
        return 'datastore_dump'
    if endpoint.startswith('api.'):
        return 'datastore'
    return None


def record_download(resource: model.Resource, user_id: Optional[str],
                    channel: str, grant_id: Optional[str]) -> None:
    """Insert one ``rewi_download_event``. Never breaks the download."""
    pkg = resource.package
    tier = None
    org_id = None
    if pkg is not None:
        from ckanext.rewi_schemas.access import policy
        tier = policy.tier_of(pkg)
        org_id = pkg.owner_org
    try:
        # A separate session: a failed insert must not roll back, and a
        # successful one not commit, the caller's work (side_session.py).
        with side_session() as session:
            session.add(DownloadEvent(
                resource_id=resource.id,
                package_id=pkg.id if pkg is not None else None,
                org_id=org_id, user_id=user_id, tier=tier, channel=channel,
                grant_id=grant_id))
    except Exception:
        log.exception('Download event not recorded for %s', resource.id)


def _safe_write(actor_id: Optional[str], action: str,
                object_type: Optional[str], object_id: Optional[str],
                org_id: Optional[str],
                detail: Optional[Dict[str, Any]] = None) -> None:
    """Audit from a signal must never fail the action that already
    succeeded; a failure is logged loudly instead.

    The row is written in a separate session (side_session.py): these
    receivers can run inside another action's deferred transaction
    (``resource_create`` calls ``package_update`` with ``defer_commit``),
    where committing CKAN's session would store that action's work early
    and rolling it back would discard it.
    """
    try:
        with side_session() as session:
            session.add(Audit(actor_id=actor_id, action=action,
                              object_type=object_type, object_id=object_id,
                              org_id=org_id, detail=_jsonable(detail or {})))
    except Exception:
        log.exception('rewi_audit row not written: %r',
                      (actor_id, action, object_type, object_id, org_id))


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ('true', 'false'):
            return lowered == 'true'
        return value.strip() or None
    return value


def _state_fields():
    """The watched fields and the embargo fields."""
    from ckanext.rewi_schemas.access import embargo
    return [field for field, _action in WATCHED_FIELDS] + [
        embargo.UNTIL_FIELD, embargo.REASON_FIELD]


def state_of(pkg: model.Package) -> Dict[str, Any]:
    """The watched fields of a dataset as stored now."""
    extras = pkg.extras or {}
    state = {field: extras.get(field) for field in _state_fields()}
    state['private'] = bool(pkg.private)
    state['owner_org'] = pkg.owner_org
    return state


def previous_from_activity(package_id: str, current_modified: Any
                           ) -> Optional[Dict[str, Any]]:
    """The watched fields from the newest activity snapshot older than the
    current version.

    Fallback for updates that did not pass through the tier validators
    (e.g. a dataset type without ``rewi_access_tier``). Activities whose
    snapshot already shows the current ``metadata_modified`` (this very
    update, if activity's own subscriber ran first) are skipped, so the
    result does not depend on subscriber order.
    """
    try:
        from ckanext.activity.model import Activity
    except ImportError:
        return None
    current = current_modified.isoformat() if hasattr(
        current_modified, 'isoformat') else str(current_modified or '')
    try:
        # A separate session: this runs inside package_update's signal,
        # possibly in resource_create's deferred transaction, and a failed
        # query must not roll that back (side_session.py).
        with side_session() as session:
            rows = (session.query(Activity)
                    .filter(Activity.object_id == package_id)
                    .order_by(Activity.timestamp.desc())
                    .limit(5).all())
    except Exception:  # activity plugin never migrated
        log.debug('activity not readable for %s', package_id, exc_info=True)
        return None
    for row in rows:
        snapshot = (row.data or {}).get('package') or {}
        if not snapshot or snapshot.get('metadata_modified') == current:
            continue
        state = {field: snapshot.get(field) for field in _state_fields()}
        state['private'] = bool(snapshot.get('private'))
        state['owner_org'] = snapshot.get('owner_org')
        return state
    return None


# -- activity permission labels -----------------------------------------------

RELABEL_SQL = sa.text(
    "UPDATE activity SET permission_labels = ARRAY['member-' || :org_id] "
    "WHERE object_id = :package_id "
    "AND permission_labels IS DISTINCT FROM ARRAY['member-' || :org_id]")


def relabel_activities(package_id: str, org_id: Optional[str]) -> int:
    """Restrict every activity of a now-private dataset to its org.

    Runs on its own connection and commits at once, after the update that
    made the dataset private has committed, so earlier public snapshots stop
    being readable immediately rather than at the next nightly reconcile.
    Returns the number of re-labelled rows (0 if the activity table does not
    exist).
    """
    if not org_id:
        return 0
    try:
        with model.meta.engine.begin() as conn:
            result = conn.execute(RELABEL_SQL, {'org_id': org_id,
                                                'package_id': package_id})
            return result.rowcount or 0
    except sa.exc.ProgrammingError:
        log.warning('activity table missing; nothing to re-label for %s',
                    package_id)
        return 0


def reconcile_activity() -> int:
    """Re-label the activities of every private dataset (nightly cron)."""
    total = 0
    rows = (model.Session.query(model.Package.id, model.Package.owner_org)
            .filter(model.Package.private.is_(True))
            .filter(model.Package.owner_org.isnot(None))
            .all())
    for package_id, org_id in rows:
        total += relabel_activities(package_id, org_id)
    return total


def get_subscriptions() -> Dict[Any, Any]:
    signal = toolkit.signals.action_succeeded
    return {signal: [
        {'sender': 'member_create', 'receiver': on_member_change},
        {'sender': 'member_delete', 'receiver': on_member_change},
        {'sender': 'user_invite', 'receiver': on_user_invite},
        {'sender': 'package_create', 'receiver': on_package_create},
        {'sender': 'package_update', 'receiver': on_package_update},
        {'sender': 'datastore_search', 'receiver': on_datastore_search},
    ]}
