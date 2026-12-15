# encoding: utf-8
"""DOI minting for the portal's own datasets and papers (DataCite).

The rules (client review, 2026-11):

- Only **sysadmins** reserve, publish, withdraw or delete DOIs (every
  ``rewi_doi_*`` write action; CKAN lets only sysadmins through an auth
  function that never succeeds).
- A record can get a DOI when it is an active dataset or paper
  (``rewi.doi.package_types``), PUBLIC or META-ONLY (its landing page must
  resolve for anyone), not harvested from another catalogue, not failed
  validation, without a DOI of its own (a paper with a publisher DOI keeps
  that one) and without a DOI from us already. :func:`problems` says why
  not.
- **Reserve** creates a DataCite *draft*: the DOI can go into a manuscript
  but does not resolve, and **Delete draft** removes it. **Publish** makes
  it *findable* and permanent. From then on edits to the record are sent
  to DataCite by a background job (:func:`sync`), a PRIVATE tier is
  refused to everyone but sysadmins (:func:`rewi_doi_tier_guard`), and so
  is deleting the record. **Withdraw** (``event: hide``) is for a record
  that must go: the DOI keeps resolving, to a tombstone.
- The registered URL is ``<site>/doi/<doi>`` (views.doi_landing), which
  redirects to the record while it is visible and otherwise shows the
  tombstone: the metadata last sent to DataCite (``rewi_doi.tombstone``),
  never the record's current fields.
- What is sent is built from the record as an anonymous visitor sees it
  (``package_show`` without a user, so through the access redaction),
  through datacite.build_metadata's explicit list of fields.
- The password is read from the environment (``REWI_DATACITE_PASSWORD``),
  never from an ini file, and a production API URL is refused unless
  ``ckan.site_url`` is ``rewi.doi.production_site_url``.

The ``rewi_doi`` table (migration/rewi_research) is the record of every
DOI; ``package_show`` and search results carry a findable DOI as ``doi``
(when the record has none of its own) and as ``rewi_doi``, so citations,
pages and the DCAT output use it without knowing about this module.
"""
import datetime
import logging
import os
from typing import Any, Dict, List, Optional

from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, Index,
                        Integer, UnicodeText)
from sqlalchemy.dialects.postgresql import JSONB

import ckan.model as model
from ckan.plugins import plugin_loaded, toolkit

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.side_session import side_session
from ckanext.rewi_schemas.research import datacite
from ckanext.rewi_schemas.research.doi import InvalidIdentifier, normalize_doi

log = logging.getLogger(__name__)

DRAFT, FINDABLE, REGISTERED = 'draft', 'findable', 'registered'
STATES = (DRAFT, FINDABLE, REGISTERED)
PASSWORD_ENV = 'REWI_DATACITE_PASSWORD'
PUBLIC_TIERS = ('public', 'meta_only')


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class MintedDoi(toolkit.BaseModel):
    """One DOI the portal minted or reserved. No foreign key to package:
    the row (and its tombstone) outlives a purged record."""
    __tablename__ = 'rewi_doi'
    __table_args__ = (
        Index('rewi_doi_package_idx', 'package_id', unique=True),
        CheckConstraint("state IN ('draft', 'findable', 'registered')",
                        name='rewi_doi_state_check'),
    )

    doi = Column(UnicodeText, primary_key=True)
    package_id = Column(UnicodeText, nullable=False)
    package_type = Column(UnicodeText, nullable=False)
    state = Column(UnicodeText, nullable=False)
    created = Column(DateTime(timezone=True), nullable=False, default=now)
    created_by = Column(UnicodeText)
    published_at = Column(DateTime(timezone=True))
    published_by = Column(UnicodeText)
    publication_year = Column(Integer)
    metadata_hash = Column(UnicodeText)
    last_synced_at = Column(DateTime(timezone=True))
    sync_pending = Column(Boolean, nullable=False, default=False)
    last_error = Column(UnicodeText)
    withdrawn_at = Column(DateTime(timezone=True))
    withdrawn_by = Column(UnicodeText)
    withdrawn_reason = Column(UnicodeText)
    tombstone = Column(JSONB)

    def as_dict(self, full: bool = False) -> Dict[str, Any]:
        out = {'doi': self.doi, 'state': self.state,
               'url': 'https://doi.org/' + self.doi,
               'package_id': self.package_id,
               'package_type': self.package_type,
               'publication_year': self.publication_year,
               'published_at': _iso(self.published_at),
               'withdrawn_at': _iso(self.withdrawn_at)}
        if full:
            out.update(created=_iso(self.created), created_by=self.created_by,
                       published_by=self.published_by,
                       last_synced_at=_iso(self.last_synced_at),
                       sync_pending=bool(self.sync_pending),
                       last_error=self.last_error,
                       withdrawn_by=self.withdrawn_by,
                       withdrawn_reason=self.withdrawn_reason)
        return out


def _iso(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat() if value else None


# -- configuration ------------------------------------------------------------

def enabled() -> bool:
    return toolkit.asbool(toolkit.config.get('rewi.doi.enabled'))


def package_types() -> List[str]:
    value = toolkit.config.get('rewi.doi.package_types') or 'dataset paper'
    if isinstance(value, str):
        value = value.split()
    return [str(v) for v in value]


def settings() -> datacite.Settings:
    get = toolkit.config.get
    return datacite.Settings(
        api_url=get('rewi.doi.api_url') or datacite.TEST_API_URL,
        prefix=get('rewi.doi.prefix') or '',
        repository_id=get('rewi.doi.repository_id') or '',
        password=os.environ.get(PASSWORD_ENV, ''),
        publisher=get('rewi.doi.publisher') or '',
        publisher_ror=get('rewi.doi.publisher_ror') or '',
        site_url=get('ckan.site_url') or '',
        production_site_url=get('rewi.doi.production_site_url') or '',
        timeout=toolkit.asint(get('rewi.doi.timeout') or
                              datacite.DEFAULT_TIMEOUT))


def make_client() -> datacite.Client:
    """The DataCite client; tests replace this function."""
    return datacite.Client(settings())


# -- lookups ------------------------------------------------------------------

def row_for_package(package_id: Optional[str], session: Any = None
                    ) -> Optional[MintedDoi]:
    if not package_id:
        return None
    return ((session or model.Session).query(MintedDoi)
            .filter(MintedDoi.package_id == package_id).one_or_none())


def row_for_doi(doi: Optional[str]) -> Optional[MintedDoi]:
    try:
        doi = normalize_doi(doi or '')
    except InvalidIdentifier:
        return None
    if not doi:
        return None
    return model.Session.get(MintedDoi, doi)


def rows_for_packages(ids: List[str], session: Any = None
                      ) -> Dict[str, MintedDoi]:
    if not ids:
        return {}
    rows = ((session or model.Session).query(MintedDoi)
            .filter(MintedDoi.package_id.in_(ids)).all())
    return {row.package_id: row for row in rows}


def _package(package_ref: Optional[str]) -> model.Package:
    pkg = model.Package.get(package_ref) if package_ref else None
    if pkg is None:
        raise toolkit.ObjectNotFound(toolkit._('Record not found'))
    return pkg


def _extra(pkg: model.Package, key: str) -> str:
    return str((pkg.extras or {}).get(key) or '').strip()


# -- eligibility --------------------------------------------------------------

def problems(pkg: model.Package,
             row: Optional[MintedDoi] = None) -> List[str]:
    """Why ``pkg`` cannot get (or publish) a DOI now ([] when it can).
    ``row`` is its own draft, whose DOI the record may already carry."""
    out = []
    record_type = pkg.type or cfg.DATASET
    if record_type not in package_types():
        out.append(toolkit._('Only datasets and papers get DOIs.'))
    if pkg.state != 'active':
        out.append(toolkit._('The record is not active.'))
    tier = _extra(pkg, 'rewi_access_tier') or (
        'private' if pkg.private else 'public')
    if tier not in PUBLIC_TIERS or pkg.private:
        out.append(toolkit._(
            'Only Public and Restricted Access records get DOIs: the DOI must lead '
            'anyone to the record page.'))
    if _extra(pkg, 'rewi_harvest_source'):
        out.append(toolkit._(
            'Harvested records belong to their source catalogue, which '
            'issues their identifiers.'))
    if _extra(pkg, 'rewi_package_validation_status') == 'failure':
        out.append(toolkit._('The dataset failed validation.'))
    if _extra(pkg, 'doi') and (row is None or _extra(pkg, 'doi') != row.doi):
        out.append(toolkit._(
            'The record already has a DOI ({doi}); it keeps that one.').format(
            doi=_extra(pkg, 'doi')))
    return out


# -- metadata -----------------------------------------------------------------

def _anonymous_show(package_id: str, ignore_missing=False
                    ) -> Optional[Dict[str, Any]]:
    """The record as a signed-out visitor sees it, or None."""
    try:
        return toolkit.get_action('package_show')(
            {'user': '', 'ignore_auth': False},
            {'id': package_id})
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):
        if ignore_missing:
            return None
        raise toolkit.ValidationError({'doi': [toolkit._(
            'The record is not visible to the public, so its DOI metadata '
            'cannot be built.')]})


def _project_for(pkg_dict: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ref = pkg_dict.get(cfg.DATASET_PROJECT_FIELD)
    if not ref:
        refs = pkg_dict.get(cfg.PAPER_PROJECTS_FIELD) or []
        ref = refs[0] if isinstance(refs, list) and refs else None
    return _anonymous_show(ref, ignore_missing=True) if ref else None


def _related_dois(pkg_dict: Dict[str, Any]) -> List[str]:
    ids = pkg_dict.get(cfg.RELATED_DATASETS_FIELD) or []
    if not isinstance(ids, list):
        return []
    rows = rows_for_packages([str(i) for i in ids])
    return [row.doi for row in rows.values() if row.state == FINDABLE]


def publication_year(pkg_dict: Dict[str, Any],
                     row: Optional[MintedDoi] = None) -> int:
    if row is not None and row.publication_year:
        return int(row.publication_year)
    year = str(pkg_dict.get('year') or '').strip()
    if year.isdigit() and len(year) == 4:
        return int(year)
    return now().year


def build(pkg: model.Package, row: Optional[MintedDoi] = None):
    """(attributes, landing url template) for ``pkg``; the URL needs the
    DOI, so it is filled in by the caller."""
    pkg_dict = _anonymous_show(pkg.id)
    org = model.Group.get(pkg.owner_org) if pkg.owner_org else None
    project = _project_for(pkg_dict)
    project_url = ''
    if project is not None:
        project_url = '{}/project/{}'.format(
            (toolkit.config.get('ckan.site_url') or '').rstrip('/'),
            project['id'])
    attrs = datacite.build_metadata(
        pkg_dict, pkg.type or cfg.DATASET, settings(),
        publication_year(pkg_dict, row),
        org_title=(org.title or org.name) if org is not None else '',
        project=project, project_url=project_url,
        related_dois=_related_dois(pkg_dict))
    return attrs


def _tombstone(pkg: model.Package, attrs: Dict[str, Any]) -> Dict[str, Any]:
    return {'title': (attrs.get('titles') or [{}])[0].get('title'),
            'creators': [c.get('name') for c in attrs.get('creators') or []],
            'publisher': (attrs.get('publisher') or {}).get('name'),
            'publicationYear': attrs.get('publicationYear'),
            'resourceType': (attrs.get('types') or {}).get('resourceType'),
            'description': ((attrs.get('descriptions') or [{}])[0]
                            .get('description')),
            'package_type': pkg.type, 'package_name': pkg.name}


def _require_complete(attrs: Dict[str, Any]) -> None:
    missing = datacite.missing_properties(attrs)
    if missing:
        raise toolkit.ValidationError({'doi': [toolkit._(
            'DataCite needs {fields}; fill them in on the record first.'
        ).format(fields=', '.join(missing))]})


def _call(fn, *args):
    try:
        return fn(*args)
    except datacite.DataCiteError as exc:
        raise toolkit.ValidationError({'doi': [str(exc)]}) from None


def _audit(context, action: str, pkg: model.Package, detail: Dict[str, Any]):
    if not plugin_loaded('rewi_access'):
        return
    from ckanext.rewi_schemas.access import audit
    audit.write_audit(_user_id(context), action, 'package', pkg.id,
                      pkg.owner_org, detail, commit=False)


def _user_id(context) -> Optional[str]:
    user = context.get('auth_user_obj')
    if isinstance(user, model.User):
        return user.id
    found = model.User.get(context.get('user') or '') if context.get(
        'user') else None
    return found.id if found is not None else None


def _reindex(package_id: str) -> None:
    from ckan.lib.search import rebuild
    try:
        rebuild(package_id)
    except Exception:
        log.exception('Reindex after DOI change failed for %s', package_id)


# -- actions ------------------------------------------------------------------

def _enabled_or_fail() -> None:
    if not enabled():
        raise toolkit.ValidationError({'doi': [toolkit._(
            'DOI minting is switched off (rewi.doi.enabled).')]})


def rewi_doi_show(context, data_dict):
    """The record's DOI and whether it could get one.

    :param id: dataset or paper id or name
    :returns: ``{doi: {...} or None, eligible, problems, enabled}``; the
        DOI's sync details and the problems only for sysadmins.
    """
    pkg = _package(data_dict.get('id'))
    toolkit.check_access('rewi_doi_show', context, {'id': pkg.id})
    row = row_for_package(pkg.id)
    user = context.get('auth_user_obj')
    full = bool(isinstance(user, model.User) and user.sysadmin)
    if row is not None and row.state == DRAFT and not full:
        row = None
    out: Dict[str, Any] = {'doi': row.as_dict(full) if row else None,
                           'enabled': enabled()}
    if full:
        found = problems(pkg) if row is None else []
        out.update(eligible=not found and enabled(), problems=found,
                   configuration=settings().problems())
    return out


def rewi_doi_preview(context, data_dict):
    """The DataCite metadata that Reserve or Publish would send.

    :param id: dataset or paper id or name
    """
    pkg = _package(data_dict.get('id'))
    toolkit.check_access('rewi_doi_reserve', context, {'id': pkg.id})
    row = row_for_package(pkg.id)
    attrs = build(pkg, row)
    doi = row.doi if row else '{}/<assigned by DataCite>'.format(
        settings().prefix or '10.xxxxx')
    return {'attributes': attrs, 'url': settings().landing_url(doi),
            'missing': datacite.missing_properties(attrs)}


def rewi_doi_reserve(context, data_dict):
    """Reserve a draft DOI for a record (sysadmins).

    :param id: dataset or paper id or name
    """
    _enabled_or_fail()
    pkg = _package(data_dict.get('id'))
    toolkit.check_access('rewi_doi_reserve', context, {'id': pkg.id})
    if row_for_package(pkg.id) is not None:
        raise toolkit.ValidationError({'doi': [toolkit._(
            'This record already has a DOI.')]})
    found = problems(pkg)
    if found:
        raise toolkit.ValidationError({'doi': found})
    attrs = build(pkg)
    _require_complete(attrs)
    client = make_client()
    doi = _call(client.create_draft, attrs)
    url = settings().landing_url(doi)
    # The URL needs the DOI DataCite just chose.
    _call(client.update, doi, attrs, url)
    row = MintedDoi(doi=doi, package_id=pkg.id, package_type=pkg.type,
                    state=DRAFT, created_by=_user_id(context),
                    publication_year=attrs['publicationYear'],
                    metadata_hash=datacite.metadata_hash(attrs, url),
                    last_synced_at=now(), tombstone=_tombstone(pkg, attrs))
    model.Session.add(row)
    _audit(context, 'doi.reserve', pkg, {'doi': doi})
    model.Session.commit()
    return row.as_dict(full=True)


def rewi_doi_publish(context, data_dict):
    """Make a record's DOI findable: permanent (sysadmins). Reserves one
    first when the record has none.

    :param id: dataset or paper id or name
    """
    _enabled_or_fail()
    pkg = _package(data_dict.get('id'))
    toolkit.check_access('rewi_doi_publish', context, {'id': pkg.id})
    row = row_for_package(pkg.id)
    if row is None:
        rewi_doi_reserve(context, data_dict)
        row = row_for_package(pkg.id)
    if row.state != DRAFT:
        raise toolkit.ValidationError({'doi': [toolkit._(
            'The DOI is already published.')]})
    found = problems(pkg, row)
    if found:
        raise toolkit.ValidationError({'doi': found})
    attrs = build(pkg, row)
    _require_complete(attrs)
    url = settings().landing_url(row.doi)
    _call(make_client().publish, row.doi, attrs, url)
    row.state = FINDABLE
    row.published_at = now()
    row.published_by = _user_id(context)
    row.metadata_hash = datacite.metadata_hash(attrs, url)
    row.last_synced_at = now()
    row.sync_pending = False
    row.last_error = None
    row.tombstone = _tombstone(pkg, attrs)
    _audit(context, 'doi.publish', pkg, {'doi': row.doi})
    model.Session.commit()
    _reindex(pkg.id)
    return row.as_dict(full=True)


def rewi_doi_delete_draft(context, data_dict):
    """Delete a record's draft DOI (sysadmins). Findable DOIs are
    permanent: use rewi_doi_withdraw.

    :param id: dataset or paper id or name
    """
    pkg = _package(data_dict.get('id'))
    toolkit.check_access('rewi_doi_delete_draft', context, {'id': pkg.id})
    row = row_for_package(pkg.id)
    if row is None or row.state != DRAFT:
        raise toolkit.ValidationError({'doi': [toolkit._(
            'Only a draft DOI can be deleted.')]})
    _call(make_client().delete_draft, row.doi)
    doi = row.doi
    model.Session.delete(row)
    _audit(context, 'doi.delete_draft', pkg, {'doi': doi})
    model.Session.commit()
    return {'doi': doi, 'deleted': True}


def rewi_doi_withdraw(context, data_dict):
    """Withdraw a findable DOI (sysadmins): DataCite stops indexing it and
    its landing page shows the tombstone. The record can then be made
    PRIVATE or deleted.

    :param id: dataset or paper id or name
    :param reason: shown on the tombstone (required)
    """
    pkg = _package(data_dict.get('id'))
    toolkit.check_access('rewi_doi_withdraw', context, {'id': pkg.id})
    reason = str(data_dict.get('reason') or '').strip()
    if not reason:
        raise toolkit.ValidationError({'reason': [toolkit._(
            'Say why the record is withdrawn; the reason is shown where the '
            'DOI leads.')]})
    row = row_for_package(pkg.id)
    if row is None or row.state != FINDABLE:
        raise toolkit.ValidationError({'doi': [toolkit._(
            'Only a published DOI can be withdrawn.')]})
    _call(make_client().hide, row.doi)
    row.state = REGISTERED
    row.withdrawn_at = now()
    row.withdrawn_by = _user_id(context)
    row.withdrawn_reason = reason
    _audit(context, 'doi.withdraw', pkg, {'doi': row.doi, 'reason': reason})
    model.Session.commit()
    _reindex(pkg.id)
    return row.as_dict(full=True)


def sync(package_id: str) -> Optional[str]:
    """Send a record's current metadata to DataCite when it changed
    (background job and ``ckan rewi-doi sync``). Returns an error message,
    or None."""
    row = row_for_package(package_id)
    if row is None or row.state == REGISTERED:
        return None
    pkg = model.Package.get(package_id)
    if pkg is None or pkg.state != 'active':
        return None
    try:
        attrs = build(pkg, row)
        url = settings().landing_url(row.doi)
        digest = datacite.metadata_hash(attrs, url)
        if digest != row.metadata_hash:
            make_client().update(row.doi, attrs, url)
            row.metadata_hash = digest
            row.tombstone = _tombstone(pkg, attrs)
        row.last_synced_at = now()
        row.sync_pending = False
        row.last_error = None
        model.Session.commit()
        return None
    except (datacite.DataCiteError, toolkit.ValidationError) as exc:
        model.Session.rollback()
        row = row_for_package(package_id)
        message = str(exc.error_dict if isinstance(
            exc, toolkit.ValidationError) else exc)
        row.sync_pending = True
        row.last_error = message
        model.Session.commit()
        log.warning('DOI sync for %s failed: %s', package_id, message)
        return message


def sync_job(package_id: str) -> None:
    sync(package_id)


def enqueue_sync(package_id: str) -> None:
    """Queue a sync after an edit. Marks the row first, so the nightly
    ``ckan rewi-doi sync`` retries it if the job never runs."""
    row = row_for_package(package_id)
    if row is None or row.state == REGISTERED:
        return
    row.sync_pending = True
    model.Session.commit()
    try:
        toolkit.enqueue_job(sync_job, [package_id],
                            title='DOI metadata sync {}'.format(package_id))
    except Exception:
        log.warning('Could not queue the DOI sync of %s; the nightly '
                    'sync will send it', package_id, exc_info=True)


# -- auth ---------------------------------------------------------------------

def rewi_doi_show_auth(context, data_dict):
    try:
        toolkit.check_access('package_show', dict(context),
                             {'id': data_dict.get('id')})
    except toolkit.NotAuthorized:
        return {'success': False}
    return {'success': True}


def _sysadmins_only(context, data_dict):
    """Never true: CKAN lets sysadmins through before calling it."""
    return {'success': False, 'msg': toolkit._(
        'Only sysadmins manage DOIs.')}


@toolkit.chained_auth_function
def package_delete(next_auth, context, data_dict):
    """A record whose DOI is findable is withdrawn first (sysadmins);
    nobody else may delete it."""
    pkg = model.Package.get((data_dict or {}).get('id') or '')
    row = row_for_package(pkg.id) if pkg is not None else None
    if row is not None and row.state == FINDABLE:
        return {'success': False, 'msg': toolkit._(
            'This record has a published DOI. A sysadmin must withdraw the '
            'DOI before it can be deleted.')}
    return next_auth(context, data_dict)


def get_actions() -> Dict[str, Any]:
    return {
        'rewi_doi_show': rewi_doi_show,
        'rewi_doi_preview': rewi_doi_preview,
        'rewi_doi_reserve': rewi_doi_reserve,
        'rewi_doi_publish': rewi_doi_publish,
        'rewi_doi_delete_draft': rewi_doi_delete_draft,
        'rewi_doi_withdraw': rewi_doi_withdraw,
    }


def get_auth_functions() -> Dict[str, Any]:
    return {
        'rewi_doi_show': rewi_doi_show_auth,
        'rewi_doi_reserve': _sysadmins_only,
        'rewi_doi_publish': _sysadmins_only,
        'rewi_doi_delete_draft': _sysadmins_only,
        'rewi_doi_withdraw': _sysadmins_only,
        'package_delete': package_delete,
    }


# -- validators ---------------------------------------------------------------

def rewi_doi_tier_guard(key, data, errors, context):
    """Dataset tier: a record with a published DOI cannot be made PRIVATE
    except by a sysadmin (who withdraws the DOI); the DOI must keep
    leading somewhere."""
    if data.get(key) != 'private':
        return
    package_id = data.get(('id',))
    row = row_for_package(package_id) if package_id else None
    if row is None or row.state != FINDABLE:
        return
    user = context.get('auth_user_obj')
    if not isinstance(user, model.User):
        user = model.User.get(context.get('user') or '') if context.get(
            'user') else None
    if context.get('ignore_auth') or (user is not None and user.sysadmin):
        return
    errors[key].append(toolkit._(
        'This dataset has a published DOI ({doi}), which must keep leading '
        'to it. Ask a sysadmin to withdraw the DOI first.').format(
            doi=row.doi))


def check_doi_field(package_id: Optional[str], doi: str) -> Optional[str]:
    """For rewi_doi_normalize_unique: an error when ``doi`` is one of ours
    on another record, or when this record's own minted DOI is replaced.
    """
    own = row_for_package(package_id)
    if own is not None and doi and doi != own.doi:
        return toolkit._(
            'This record has the DOI {doi}, minted by the portal; it cannot '
            'be replaced.').format(doi=own.doi)
    other = row_for_doi(doi)
    if other is not None and other.package_id != package_id:
        return toolkit._('This DOI was minted by the portal for another '
                         'record.')
    return None


# -- what records carry -------------------------------------------------------

def _decorate(pkg_dict: Dict[str, Any], row: Optional[MintedDoi]) -> None:
    if row is None or row.state == DRAFT:
        return
    pkg_dict['rewi_doi'] = {'doi': row.doi, 'state': row.state,
                            'url': 'https://doi.org/' + row.doi}
    if row.state == FINDABLE and not pkg_dict.get('doi'):
        pkg_dict['doi'] = row.doi


def after_dataset_show(context, pkg_dict) -> None:
    if not isinstance(pkg_dict, dict) or not pkg_dict.get('id'):
        return
    try:
        # A separate session, never a rollback of CKAN's: package_show runs
        # inside package_update before its commit, and a rollback there
        # would discard the update (the same for the hooks below; see
        # side_session.py).
        with side_session() as session:
            row = row_for_package(pkg_dict['id'], session)
    except Exception:  # the table may be missing before the migration
        log.debug('rewi_doi lookup failed', exc_info=True)
        return
    _decorate(pkg_dict, row)


def after_dataset_search(results: List[Dict[str, Any]]) -> None:
    ids = [r.get('id') for r in results if isinstance(r, dict) and
           r.get('id')]
    try:
        with side_session() as session:
            rows = rows_for_packages(ids, session)
    except Exception:
        log.debug('rewi_doi lookup failed', exc_info=True)
        return
    for result in results:
        if isinstance(result, dict):
            _decorate(result, rows.get(result.get('id')))


def after_dataset_update(pkg_dict) -> None:
    if not isinstance(pkg_dict, dict) or not pkg_dict.get('id'):
        return
    try:
        with side_session() as session:
            row = row_for_package(pkg_dict['id'], session)
    except Exception:
        log.debug('rewi_doi lookup failed', exc_info=True)
        return
    if row is not None and row.state in (DRAFT, FINDABLE):
        enqueue_sync(pkg_dict['id'])


def after_dataset_delete(pkg_dict) -> None:
    """A deleted record's draft DOI goes too (drafts never resolved)."""
    package_id = (pkg_dict or {}).get('id')
    row = row_for_package(package_id) if package_id else None
    if row is None or row.state != DRAFT:
        return
    try:
        make_client().delete_draft(row.doi)
    except datacite.DataCiteError:
        log.warning('Could not delete draft DOI %s at DataCite', row.doi)
        return
    model.Session.delete(row)
    model.Session.commit()
