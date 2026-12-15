# encoding: utf-8
"""Turn :mod:`seed.plan` into a demo portal (``ckan rewi-seed demo``).

Why it goes through the public actions (``package_create``,
``resource_create``, ``rewi_access_request_decide``, ...) instead of writing
rows: the seed then exercises the same validators, sync validation,
package validation jobs, catalog mirror and audit trail as a person using
the portal, so a demo that loads is itself a smoke test. The two
exceptions write the model directly and say so in the audit trail or the
code: making a sysadmin, and moving the "expired" grant into the past
(the API rightly refuses an expiry date that is not in the future).

Idempotent: every object is looked up by name first and only what is
missing is created. Existing objects are not edited (``--reset`` purges
and recreates everything the plan owns). Running it twice changes
nothing.
"""
import datetime
import io
import logging
import os
import secrets
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import ckan.model as model
import ckan.plugins.toolkit as toolkit

from ckanext.rewi_schemas.seed import files, plan

log = logging.getLogger(__name__)

ENABLED_KEY = 'rewi.seed.enabled'
PASSWORD_ENV_KEY = 'rewi.seed.password_env'
DEFAULT_PASSWORD_ENV = 'REWI_SEED_PASSWORD'
TOKEN_NAME = 'rewi-e2e'
#: Marks every seeded record, so people (and search) can tell demo data.
TAG = 'rewi-demo'
#: CKAN core's minimum (ckan/logic/validators.py user_password_validator).
MIN_PASSWORD_LENGTH = 8


class SeedRefused(RuntimeError):
    """The seed must not run here (rewi.seed.enabled is not true)."""


def enabled() -> bool:
    return toolkit.asbool(toolkit.config.get(ENABLED_KEY, False))


def require_enabled() -> None:
    """Demo users with known passwords must never reach production: the
    key is set only in deploy/config/{dev,staging} and CI."""
    if not enabled():
        raise SeedRefused(
            'Refusing to seed: {} is not true. It is set only in the dev '
            'and staging overlays and CI, never in production.'.format(
                ENABLED_KEY))


# -- passwords ----------------------------------------------------------------

def password_env_names(user_name: str) -> List[str]:
    """Where a user's password comes from, most specific first:
    ``REWI_SEED_PASSWORD_<USER>`` then ``REWI_SEED_PASSWORD`` (the prefix
    is ``rewi.seed.password_env``)."""
    base = toolkit.config.get(PASSWORD_ENV_KEY) or DEFAULT_PASSWORD_ENV
    return ['{}_{}'.format(base, user_name.upper()), base]


def password_for(user_name: str,
                 environ: Optional[Dict[str, str]] = None) -> Optional[str]:
    environ = os.environ if environ is None else environ
    for name in password_env_names(user_name):
        value = environ.get(name)
        if value:
            if len(value) < MIN_PASSWORD_LENGTH:
                raise SeedRefused('{} is shorter than {} characters'.format(
                    name, MIN_PASSWORD_LENGTH))
            return value
    return None


# -- results ------------------------------------------------------------------

@dataclass
class Summary:
    created: Dict[str, List[str]] = field(default_factory=dict)
    kept: Dict[str, int] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    #: Generated passwords (only when no REWI_SEED_PASSWORD* was set).
    generated_passwords: Dict[str, str] = field(default_factory=dict)
    package_ids: List[str] = field(default_factory=list)

    def add(self, kind: str, name: str) -> None:
        self.created.setdefault(kind, []).append(name)

    def keep(self, kind: str) -> None:
        self.kept[kind] = self.kept.get(kind, 0) + 1

    def lines(self) -> List[str]:
        kinds = sorted(set(self.created) | set(self.kept))
        out = ['{:22} {:4} created, {:4} already there'.format(
            kind, len(self.created.get(kind, [])), self.kept.get(kind, 0))
            for kind in kinds]
        out += ['warning: {}'.format(w) for w in self.warnings]
        return out


# -- the seeder ---------------------------------------------------------------

class Seeder(object):
    """Creates what :mod:`plan` describes. ``echo`` receives progress."""

    def __init__(self, echo: Callable[[str], None] = log.info,
                 environ: Optional[Dict[str, str]] = None):
        self.echo = echo
        self.environ = os.environ if environ is None else environ
        self.summary = Summary()
        site_user = toolkit.get_action('get_site_user')(
            {'ignore_auth': True}, {})
        self.site_user = site_user['name']
        # get_site_user returns the name (and apikey) only.
        self.site_user_id = model.User.get(self.site_user).id

    # contexts: a fresh dict per call (actions mutate them)
    def ctx(self, user: Optional[str] = None, **flags: Any) -> Dict[str, Any]:
        context: Dict[str, Any] = {'user': user or self.site_user}
        context.update(flags)
        return context

    def action(self, name: str, data: Dict[str, Any],
               user: Optional[str] = None, **flags: Any) -> Any:
        return toolkit.get_action(name)(self.ctx(user, **flags), data)

    # -- entry points ---------------------------------------------------------

    def run(self, reset: bool = False, warehouse: bool = True,
            boundaries: bool = True) -> Summary:
        require_enabled()
        if reset:
            self.reset()
        self.echo('organizations')
        for org in plan.ORGS:
            self.ensure_org(org)
        self.echo('users and memberships')
        for user in plan.USERS:
            self.ensure_user(user, reset_password=reset)
        for user in plan.USERS:
            for org, role in user.memberships:
                self.ensure_membership(org, user.name, role)
        self.echo('projects ({})'.format(len(plan.projects())))
        for project in plan.projects():
            self.ensure_project(project)
        self.echo('datasets ({})'.format(len(plan.datasets())))
        for item in plan.datasets():
            self.ensure_dataset(item)
        self.echo('papers ({})'.format(len(plan.PAPERS)))
        for paper in plan.PAPERS:
            self.ensure_paper(paper)
        self.echo('grants and requests')
        for grant in plan.GRANTS:
            self.ensure_grant(grant)
        for request in plan.ACCESS_REQUESTS:
            self.ensure_access_request(request)
        for request in plan.MEMBERSHIP_REQUESTS:
            self.ensure_membership_request(request)
        if warehouse:
            self.echo('warehouse catalog and marts')
            self.sync_warehouse(boundaries=boundaries)
        return self.summary

    # -- organizations, users, memberships ------------------------------------

    def ensure_org(self, org: plan.Org) -> Dict[str, Any]:
        existing = model.Group.get(org.name)
        if existing is not None and existing.state != 'active':
            # A deleted organization still holds its name; purge it so the
            # plan's one can be created.
            self.action('organization_purge', {'id': existing.id})
            existing = None
        if existing is not None:
            self.summary.keep('organization')
            return {'id': existing.id, 'name': existing.name}
        created = self.action('organization_create', {
            'name': org.name, 'title': org.title,
            'description': org.description})
        self.summary.add('organization', org.name)
        return created

    def ensure_user(self, user: plan.User,
                    reset_password: bool = False) -> model.User:
        password = password_for(user.name, self.environ)
        existing = model.User.get(user.name)
        if existing is None:
            if password is None:
                password = secrets.token_urlsafe(12)
                self.summary.generated_passwords[user.name] = password
            self.action('user_create', {
                'name': user.name, 'email': user.email,
                'password': password, 'fullname': user.fullname})
            existing = model.User.get(user.name)
            self.summary.add('user', user.name)
        else:
            self.summary.keep('user')
        changed = False
        if existing.state != 'active':
            existing.state = 'active'
            changed = True
        if bool(existing.sysadmin) != user.sysadmin:
            # CKAN has no action for this (``ckan sysadmin add`` writes the
            # model too).
            existing.sysadmin = user.sysadmin
            changed = True
        if reset_password and password is not None:
            existing.password = password
            changed = True
        if changed:
            model.Session.add(existing)
            model.Session.commit()
        return existing

    def ensure_membership(self, org: str, user_name: str, role: str) -> None:
        group = model.Group.get(org)
        user = model.User.get(user_name)
        member = model.Session.query(model.Member).filter(
            model.Member.group_id == group.id,
            model.Member.table_name == 'user',
            model.Member.table_id == user.id,
            model.Member.state == 'active').first()
        if member is not None and member.capacity == role:
            self.summary.keep('membership')
            return
        self.action('organization_member_create', {
            'id': group.id, 'username': user_name, 'role': role})
        self.summary.add('membership', '{}:{}={}'.format(org, user_name,
                                                         role))

    # -- packages -------------------------------------------------------------

    def _existing_package(self, name: str) -> Optional[Dict[str, Any]]:
        pkg = model.Package.get(name)
        if pkg is None:
            return None
        if pkg.state != 'active':
            self.action('dataset_purge', {'id': pkg.id})
            return None
        return self.action('package_show', {'id': pkg.id})

    def _ensure_package(self, kind: str, data: Dict[str, Any],
                        resources, type_key: Optional[str] = None,
                        **flags: Any) -> Dict[str, Any]:
        pkg = self._existing_package(data['name'])
        if pkg is None:
            pkg = self.action('package_create', data, **flags)
            self.summary.add(kind, data['name'])
        else:
            self.summary.keep(kind)
        self.summary.package_ids.append(pkg['id'])
        for resource in resources:
            self.ensure_resource(pkg, resource, type_key, **flags)
        return pkg

    def ensure_resource(self, pkg: Dict[str, Any], resource: plan.Resource,
                        type_key: Optional[str] = None,
                        **flags: Any) -> Dict[str, Any]:
        """Create the file when the package has no resource of that name, or
        replace it when its size differs from the planned file."""
        content, filename = files.read(resource.source)
        current = next((r for r in pkg.get('resources') or []
                        if r.get('name') == resource.name), None)
        if current is not None:
            same = (current.get('url') == resource.source[len('link:'):]
                    if resource.is_link else
                    _as_int(current.get('size')) == len(content))
            if same:
                self.summary.keep('resource')
                return current
        data: Dict[str, Any] = {
            'package_id': pkg['id'], 'name': resource.name,
            'format': resource.format, 'description': resource.description,
        }
        if resource.is_link:
            data['url'] = resource.source[len('link:'):]
        else:
            data['url'] = filename
            data['upload'] = _file_storage(
                content, filename, files.MIMETYPES.get(resource.format,
                                                       'text/csv'))
        if resource.role and type_key and type_key != plan.UNVALIDATED:
            data['validation_template'] = '{}/{}'.format(type_key,
                                                         resource.role)
        if current is not None:
            data['id'] = current['id']
            result = self.action('resource_patch', data, **flags)
        else:
            result = self.action('resource_create', data, **flags)
        self.summary.add('resource', '{}/{}'.format(pkg['name'],
                                                    resource.name))
        return result

    def ensure_project(self, project: plan.Project) -> Dict[str, Any]:
        return self._ensure_package('project', {
            'type': 'project', 'name': project.name, 'title': project.title,
            'notes': project.notes, 'owner_org': project.org,
            'rewi_access_tier': project.tier,
            'project_status': project.status,
            'start_date': project.start_date,
            'principal_investigator': project.principal_investigator or None,
            'partner_orgs': list(project.partner_orgs),
            'project_members': [{'user': u, 'role': r}
                                for u, r in project.members],
            'rewi_facilities': list(project.facilities),
            'tag_string': TAG,
        }, project.resources)

    def dataset_dict(self, item: plan.Dataset) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            'type': 'dataset', 'name': item.name, 'title': item.title,
            'notes': item.notes, 'owner_org': item.org,
            'rewi_package_type': item.package_type,
            'rewi_access_tier': item.tier, 'license_id': item.license_id,
            'rewi_allow_aggregate_use': item.allow_aggregate_use,
            # 'county' is the portal default; 'exact' is PUBLIC-only.
            'rewi_location_precision': 'county',
            'rewi_states': list(item.states),
            'rewi_taxa': list(item.taxa),
            'rewi_facilities': list(item.facilities),
            'temporal_start': item.temporal[0],
            'temporal_end': item.temporal[1],
            'contact_name': 'REWI demo data team',
            'contact_email': 'demo-data@example.org',
            'tag_string': TAG,
        }
        if item.allow_aggregate_use:
            # The demo owners' consent to contribute (access/consent.py),
            # as the dataset form asks for it.
            data['rewi_contribution_consent'] = True
        if item.embargo_until:
            data['rewi_embargo_until'] = item.embargo_until
            data['rewi_embargo_reason'] = item.embargo_reason or ''
        if item.project:
            data['research_project'] = item.project
        if item.package_type == plan.UNVALIDATED and not item.harvest_source:
            data['rewi_unvalidated_ack'] = True
        if item.harvest_source:
            data['rewi_harvest_source'] = item.harvest_source
        spatial = _spatial_of(item)
        if spatial:
            data['spatial'] = spatial
        return data

    def ensure_dataset(self, item: plan.Dataset) -> Dict[str, Any]:
        flags: Dict[str, Any] = {}
        if item.harvest_source:
            # What the DCAT harvester's import sets (rewi_dcat): the only
            # writers allowed to set rewi_harvest_source.
            from ckanext.rewi_schemas.dcat.validators import \
                HARVEST_CONTEXT_FLAG
            flags[HARVEST_CONTEXT_FLAG] = True
        if not item.expect_valid:
            # Files that fail validation are refused at upload when small
            # (sync validation, R11). Broken examples arrive the way a
            # data-package import does: validated in the background, so
            # they are stored with their errors for the owner to see.
            flags['rewi_import'] = True
        return self._ensure_package('dataset', self.dataset_dict(item),
                                    item.resources, item.package_type,
                                    **flags)

    def ensure_paper(self, paper: plan.Paper) -> Dict[str, Any]:
        return self._ensure_package('paper', {
            'type': 'paper', 'name': paper.name, 'title': paper.title,
            'owner_org': paper.org, 'doi': paper.doi, 'year': paper.year,
            'journal': paper.journal, 'notes': paper.notes,
            'authors': [{'name': n, 'affiliation': a}
                        for n, a in paper.authors],
            'open_access': paper.open_access,
            # Articles keep the publisher's licence; the tier licences
            # (client decision 2026-12-11) are for datasets.
            'license_id': 'cc-by' if paper.open_access else 'other-closed',
            'research_projects': list(paper.projects),
            'related_datasets': list(paper.datasets),
            'rewi_taxa': list(paper.taxa),
            'tag_string': TAG,
        }, paper.resources)

    # -- access: grants, requests, membership requests ------------------------

    def ensure_grant(self, grant: plan.Grant) -> None:
        from ckanext.rewi_schemas.access import model as am
        pkg = model.Package.get(grant.package)
        user = model.User.get(grant.user)
        now = am.now()
        query = model.Session.query(am.AccessGrant).filter(
            am.AccessGrant.user_id == user.id,
            am.AccessGrant.package_id == pkg.id,
            am.AccessGrant.revoked_at.is_(None))
        if grant.expired:
            found = query.filter(am.AccessGrant.expires_at <= now).first()
        else:
            found = query.filter(am.AccessGrant.expires_at > now).first()
        if found is not None:
            self.summary.keep('grant')
            return
        pending = am.pending_request(user.id, pkg.id)
        if pending is None:
            request = self.action('rewi_access_request_create', {
                'package_id': pkg.id, 'terms_accepted': True,
                'requested_days': grant.days,
                'intended_use': 'Demo grant created by ckan rewi-seed.'},
                user=grant.user)
            request_id = request['id']
        else:
            request_id = pending.id
        decided = self.action('rewi_access_request_decide', {
            'id': request_id, 'decision': 'approve',
            'note': 'Approved by the demo seed.'}, user=grant.decided_by)
        if grant.expired:
            self._backdate(decided['grant']['id'], pkg.owner_org)
        self.summary.add('grant', '{}:{}{}'.format(
            grant.user, grant.package, ' (expired)' if grant.expired else ''))

    def _backdate(self, grant_id: str, org_id: str) -> None:
        """Move a freshly approved grant into the past, as if it had run
        out: written to the model because the decide action only takes
        future expiry dates. Recorded in the audit trail like any other
        change to a grant."""
        from ckanext.rewi_schemas.access import audit
        from ckanext.rewi_schemas.access import model as am
        row = model.Session.query(am.AccessGrant).get(grant_id)
        now = am.now()
        row.granted_at = now - datetime.timedelta(days=120)
        row.expires_at = now - datetime.timedelta(days=30)
        row.expired_at = row.expires_at
        audit.write_audit(self.site_user_id, 'rewi_seed_grant_backdated',
                          'access_grant', grant_id, org_id,
                          {'expires_at': row.expires_at.isoformat(),
                           'reason': 'demo data: an expired grant'},
                          commit=False)
        model.Session.commit()

    def ensure_access_request(self, request: plan.AccessRequest) -> None:
        from ckanext.rewi_schemas.access import model as am
        pkg = model.Package.get(request.package)
        user = model.User.get(request.user)
        if am.pending_request(user.id, pkg.id) is not None:
            self.summary.keep('access request')
            return
        self.action('rewi_access_request_create', {
            'package_id': pkg.id, 'intended_use': request.intended_use,
            'terms_accepted': True}, user=request.user)
        self.summary.add('access request', '{}:{}'.format(request.user,
                                                          request.package))

    def ensure_membership_request(self,
                                  request: plan.MembershipRequest) -> None:
        from ckanext.rewi_schemas.access import model as am
        org = model.Group.get(request.org)
        user = model.User.get(request.user)
        if am.pending_membership(user.id, org.id) is not None:
            self.summary.keep('membership request')
            return
        self.action('rewi_membership_request_create', {
            'org_id': org.id, 'requested_role': request.role,
            'message': request.message}, user=request.user)
        self.summary.add('membership request', '{}:{}'.format(request.user,
                                                              request.org))

    # -- Warehouse ------------------------------------------------------------

    def sync_warehouse(self, boundaries: bool = True) -> None:
        """Mirror the seeded records into catalog.* now and rebuild the
        marts. Facts arrive later, when the evidence worker has validated
        and promoted each contributed package; each load refreshes the
        marts again. The 5/3 rule counts loaded datasets only
        (architecture.md 6.7), so the released states appear as the loads
        finish."""
        try:
            from ckanext.rewi_schemas.warehouse import db
        except ImportError:  # pragma: no cover - warehouse always ships
            return
        if not db.is_configured('loader'):
            self.summary.warnings.append(
                'Warehouse not configured: catalog and marts not updated.')
            return
        if boundaries:
            self.ensure_state_boundaries()
        from ckanext.rewi_schemas.warehouse import jobs as wh_jobs
        stats = wh_jobs.sync_catalog(package_ids=list(dict.fromkeys(
            self.summary.package_ids)))
        if stats.get('failed'):
            self.summary.warnings.append(
                '{} catalog records failed to sync (see the log)'.format(
                    stats['failed']))
        self.refresh_marts()

    def ensure_state_boundaries(self) -> None:
        """core.us_state must be loaded for any state count (the catalog
        resolves rewi_states through it). Loads the Census layer, the same
        sha256-checked file ``ckan rewi-warehouse load-boundaries`` uses,
        when the table is empty."""
        import sqlalchemy as sa
        from ckanext.rewi_schemas.warehouse import boundaries as wh_bounds
        from ckanext.rewi_schemas.warehouse import config as wh_config
        from ckanext.rewi_schemas.warehouse import db
        engine = db.get_engine('loader')
        with engine.connect() as conn:
            count = conn.execute(sa.text(
                'SELECT count(*) FROM core.us_state')).scalar()
        if count:
            return
        source = wh_bounds.SOURCES['state']
        try:
            path = wh_bounds.fetch(source,
                                   wh_config.settings().boundaries_root)
            with engine.begin() as conn:
                loaded = wh_bounds.load_file(conn, source, path)
            self.summary.add('state boundaries', '{} states'.format(loaded))
        except Exception as exc:  # network, checksum, permissions
            self.summary.warnings.append(
                'core.us_state is empty and could not be loaded ({}); run '
                '`ckan rewi-warehouse load-boundaries --layer state` and '
                '`ckan rewi-warehouse sync-catalog --full`.'.format(exc))

    def refresh_marts(self) -> None:
        try:
            from ckanext.rewi_schemas.insights import jobs as insights_jobs
        except ImportError:
            return
        try:
            insights_jobs.refresh_marts()
        except Exception as exc:  # owner URL missing, marts not built, ...
            log.exception('Mart refresh after seeding failed')
            from ckanext.rewi_schemas.warehouse import jobs as wh_jobs
            queued = wh_jobs.enqueue_mart_refresh()
            self.summary.warnings.append(
                'mart refresh failed ({}); {}'.format(
                    exc, 'queued for the evidence worker' if queued
                    else 'run `ckan rewi-insights refresh-marts`'))

    # -- reset ----------------------------------------------------------------

    def reset(self) -> None:
        """Purge everything the plan owns: packages (Warehouse rows
        retracted first), their access rows, the organizations (which drops
        their memberships). Users cannot be purged in CKAN and keep their
        names; they are reactivated, and given the env passwords again, by
        :meth:`ensure_user`. Audit rows are never deleted."""
        require_enabled()
        from ckanext.rewi_schemas.access import model as am
        self.echo('reset: purging seeded records')
        ids = []
        for name in reversed(plan.package_names()):
            pkg = model.Package.get(name)
            if pkg is None:
                continue
            ids.append(pkg.id)
            if pkg.state == 'active':
                self.action('package_delete', {'id': pkg.id})
            self._retract(pkg.id)
            self.action('dataset_purge', {'id': pkg.id})
            self.summary.add('purged package', name)
        users = [u.id for u in (model.User.get(p.name) for p in plan.USERS)
                 if u is not None]
        orgs = [g.id for g in (model.Group.get(o.name) for o in plan.ORGS)
                if g is not None]
        if ids:
            for cls in (am.AccessGrant, am.AccessRequest, am.DownloadEvent):
                model.Session.query(cls).filter(
                    cls.package_id.in_(ids)).delete(
                        synchronize_session=False)
        if users or orgs:
            model.Session.query(am.MembershipRequest).filter(
                am.MembershipRequest.user_id.in_(users)
                | am.MembershipRequest.org_id.in_(orgs)).delete(
                    synchronize_session=False)
        model.Session.commit()
        for org_id in orgs:
            self.action('organization_purge', {'id': org_id})
            self.summary.add('purged organization', org_id)

    def _retract(self, package_id: str) -> None:
        """Remove the package's Warehouse rows and catalog record now, so a
        reset never leaves facts behind a purged dataset."""
        try:
            from ckanext.rewi_schemas.warehouse import catalog, db
            from ckanext.rewi_schemas.warehouse import jobs as wh_jobs
        except ImportError:  # pragma: no cover
            return
        if not db.is_configured('loader'):
            return
        try:
            wh_jobs.retract_package(package_id)
            with db.get_engine('loader').begin() as conn:
                catalog.delete_record(conn, package_id)
        except Exception as exc:
            self.summary.warnings.append('retract {}: {}'.format(package_id,
                                                                 exc))


# -- API tokens for the e2e suite ---------------------------------------------

def issue_tokens(name: str = TOKEN_NAME) -> Dict[str, str]:
    """One fresh API token per seeded user, replacing earlier ones of the
    same name, for ``tests/e2e`` (``REWI_E2E_TOKENS``). Needs the seed to be
    enabled: these are credentials."""
    require_enabled()
    site_user = toolkit.get_action('get_site_user')({'ignore_auth': True},
                                                    {})['name']
    tokens: Dict[str, str] = {}
    for user in plan.USERS:
        if model.User.get(user.name) is None:
            raise SeedRefused('user {} does not exist: run `ckan rewi-seed '
                              'demo` first'.format(user.name))
        existing = toolkit.get_action('api_token_list')(
            {'user': site_user}, {'user_id': user.name})
        for token in existing:
            if token.get('name') == name:
                toolkit.get_action('api_token_revoke')(
                    {'user': site_user}, {'jti': token['id']})
        created = toolkit.get_action('api_token_create')(
            {'user': user.name, 'ignore_auth': True},
            {'user': user.name, 'name': name})
        tokens[user.name] = created['token']
    return tokens


# -- helpers ------------------------------------------------------------------

def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _file_storage(content: bytes, filename: str, mimetype: str):
    """What CKAN's uploader expects from a form post."""
    from werkzeug.datastructures import FileStorage
    return FileStorage(stream=io.BytesIO(content), filename=filename,
                       content_type=mimetype)


def _spatial_of(item: plan.Dataset) -> Optional[str]:
    columns = files.SPATIAL_COLUMNS.get(item.package_type)
    if not columns:
        return None
    role, lat, lon = columns
    resource = next((r for r in item.resources if r.role == role), None)
    if resource is None:
        return None
    content, _ = files.read(resource.source)
    return files.bbox_geojson(content, lat, lon) if content else None
