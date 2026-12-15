# encoding: utf-8
"""``ckan rewi-research sever-private-links [--dry-run]``: the upgrade step
for "Private datasets cannot join projects or papers; projects are never
Private" (client decision 2026-12-14, architecture.md 7.2).

It finds, in the database:

- Private datasets that name a ``research_project``: the link is removed;
- papers whose ``related_datasets`` list Private datasets: those entries are
  removed;
- Private projects: those of visible organizations become Public; those led
  by a hidden organization (access/hidden_orgs.py) are only listed, for a
  sysadmin to move to another lead or delete.

Every change goes through ``package_patch`` as the site user with
``rewi_internal`` (so the link validators let the pipeline remove links),
writes one ``rewi_audit`` row (:data:`DATASET_SEVERED`, :data:`PAPER_SEVERED`,
:data:`PROJECT_PUBLIC`) and is reported to the Administrators of the
organization concerned (one mail per organization). Running it again finds
nothing left to do. ``--dry-run`` only reports.
"""
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import ckan.model as model
from ckan.plugins import toolkit

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import links
from ckanext.rewi_schemas.research.indexing import as_list

log = logging.getLogger(__name__)

DATASET_SEVERED = 'research.project_link_severed'
PAPER_SEVERED = 'research.paper_link_severed'
PROJECT_PUBLIC = 'research.project_made_public'
MAIL_TEMPLATE = 'private_links_severed.txt'


@dataclass
class Change:
    """One record to change (or, for hidden-organization projects, to
    report)."""
    kind: str  # dataset | paper | project | hidden_project
    pkg: model.Package
    #: dataset: the project id; paper: the Private dataset ids removed.
    removed: List[str] = field(default_factory=list)
    #: The organization told about it (the Private dataset's owner for a
    #: paper entry; the record's own owner otherwise).
    org_ids: List[str] = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class Report:
    datasets: List[Change] = field(default_factory=list)
    papers: List[Change] = field(default_factory=list)
    projects: List[Change] = field(default_factory=list)
    hidden_projects: List[Change] = field(default_factory=list)
    mails: int = 0

    @property
    def changes(self) -> List[Change]:
        return self.datasets + self.papers + self.projects

    @property
    def failures(self) -> List[Change]:
        return [c for c in self.changes if c.error]


def _not_deleted(query):
    return query.filter(model.Package.state != 'deleted')


def find() -> Report:
    """What needs doing, read from the database."""
    report = Report()
    linked = _not_deleted(model.Session.query(model.Package).join(
        model.PackageExtra,
        model.PackageExtra.package_id == model.Package.id).filter(
        model.Package.type == cfg.DATASET,
        model.PackageExtra.key == cfg.DATASET_PROJECT_FIELD,
        model.PackageExtra.value != '')).order_by(model.Package.name)
    for pkg in linked:
        project = (pkg.extras or {}).get(cfg.DATASET_PROJECT_FIELD)
        if project and links.is_private_dataset(pkg):
            report.datasets.append(Change('dataset', pkg, [project],
                                          [pkg.owner_org]))
    papers = _not_deleted(model.Session.query(model.Package).filter(
        model.Package.type == cfg.PAPER)).order_by(model.Package.name)
    for paper in papers:
        private = []
        for dataset_id in as_list(
                (paper.extras or {}).get(cfg.RELATED_DATASETS_FIELD)):
            dataset = model.Package.get(dataset_id)
            if dataset is not None and links.is_private_dataset(dataset):
                private.append(dataset)
        if private:
            report.papers.append(Change(
                'paper', paper, [d.id for d in private],
                sorted({d.owner_org for d in private if d.owner_org})))
    from ckanext.rewi_schemas.access import hidden_orgs
    projects = _not_deleted(model.Session.query(model.Package).filter(
        model.Package.type == cfg.PROJECT)).order_by(model.Package.name)
    for project in projects:
        tier = (project.extras or {}).get(cfg.TIER_FIELD)
        if tier != links.PRIVATE_TIER and not (not tier and project.private):
            continue
        if hidden_orgs.is_hidden(project.owner_org):
            report.hidden_projects.append(Change(
                'hidden_project', project, org_ids=[project.owner_org]))
        else:
            report.projects.append(Change('project', project,
                                          org_ids=[project.owner_org]))
    return report


def _context() -> Dict[str, Any]:
    site_user = toolkit.get_action('get_site_user')({'ignore_auth': True}, {})
    return {'model': model, 'session': model.Session,
            'user': site_user['name'], 'ignore_auth': True,
            'rewi_internal': True}


def _patch(change: Change) -> Dict[str, Any]:
    """The package_patch for one change."""
    if change.kind == 'dataset':
        return {cfg.DATASET_PROJECT_FIELD: ''}
    if change.kind == 'paper':
        kept = [i for i in as_list((change.pkg.extras or {}).get(
            cfg.RELATED_DATASETS_FIELD)) if i not in change.removed]
        return {cfg.RELATED_DATASETS_FIELD: kept}
    return {cfg.TIER_FIELD: 'public'}


def _audit(change: Change, actor_id: Optional[str]) -> None:
    from ckanext.rewi_schemas.access.audit import write_audit
    pkg = change.pkg
    if change.kind == 'dataset':
        project = model.Package.get(change.removed[0])
        write_audit(actor_id, DATASET_SEVERED, 'package', pkg.id,
                    pkg.owner_org, {
                        'project_id': change.removed[0],
                        'project_name': project.name if project else None,
                        'reason': 'private_dataset'})
    elif change.kind == 'paper':
        write_audit(actor_id, PAPER_SEVERED, 'package', pkg.id,
                    pkg.owner_org, {'removed_dataset_ids': change.removed,
                                    'reason': 'private_dataset'})
    else:
        write_audit(actor_id, PROJECT_PUBLIC, 'package', pkg.id,
                    pkg.owner_org, {'old': 'private', 'new': 'public',
                                    'reason': 'projects_never_private'})


def apply(report: Report) -> None:
    """Make the changes in ``report`` (one commit each; a failure is
    recorded on the change and the rest go on)."""
    context = _context()
    actor = model.User.get(context['user'])
    for change in report.changes:
        try:
            toolkit.get_action('package_patch')(
                dict(context), dict(_patch(change), id=change.pkg.id))
            _audit(change, actor.id if actor else None)
        except toolkit.ValidationError as exc:
            model.Session.rollback()
            change.error = json.dumps(exc.error_dict, default=str)
        except Exception as exc:  # one bad record must not stop the rest
            model.Session.rollback()
            log.exception('sever-private-links: %s failed', change.pkg.name)
            change.error = str(exc)


def _line(change: Change) -> str:
    pkg = change.pkg
    url = '{}/{}/{}'.format(_site_url(), pkg.type, pkg.name)
    if change.kind == 'dataset':
        project = model.Package.get(change.removed[0])
        return '- Private dataset "{}" no longer belongs to the research ' \
            'project "{}": {}'.format(
                pkg.title or pkg.name,
                (project.title or project.name) if project else
                change.removed[0], url)
    if change.kind == 'paper':
        names = []
        for dataset_id in change.removed:
            dataset = model.Package.get(dataset_id)
            names.append('"{}"'.format(dataset.title or dataset.name)
                         if dataset else dataset_id)
        return '- The paper "{}" no longer lists the Private dataset(s) ' \
            '{}: {}'.format(pkg.title or pkg.name, ', '.join(names), url)
    return '- The research project "{}" is now Public (projects cannot be ' \
        'Private): {}'.format(pkg.title or pkg.name, url)


def _site_url() -> str:
    from ckanext.rewi_schemas.access import mail
    return mail.site_url()


def notify(report: Report,
           send: Optional[Callable[..., int]] = None) -> int:
    """One mail per organization to its Administrators, listing the changes
    that concern it. Returns the number of mails sent."""
    from ckanext.rewi_schemas.access import mail
    send = send or mail.send_many
    by_org: Dict[str, List[str]] = {}
    for change in report.changes:
        if change.error:
            continue
        for org_id in change.org_ids:
            if org_id:
                by_org.setdefault(org_id, []).append(_line(change))
    sent = 0
    for org_id, lines in sorted(by_org.items()):
        org = model.Group.get(org_id)
        sent += send(mail.administrators(org_id),
                     toolkit._('Private datasets and research projects: '
                               'links changed'),
                     MAIL_TEMPLATE,
                     {'org': org, 'lines': lines})
    return sent


def run(dry_run: bool = False) -> Report:
    report = find()
    if dry_run:
        return report
    apply(report)
    report.mails = notify(report)
    return report


def summary(report: Report, dry_run: bool) -> List[str]:
    """The lines the command prints."""
    out = []
    for change in report.datasets:
        out.append('dataset {}: remove research_project {}{}'.format(
            change.pkg.name, change.removed[0], _status(change, dry_run)))
    for change in report.papers:
        out.append('paper {}: remove Private datasets {}{}'.format(
            change.pkg.name, ', '.join(change.removed),
            _status(change, dry_run)))
    for change in report.projects:
        out.append('project {}: Private -> Public{}'.format(
            change.pkg.name, _status(change, dry_run)))
    for change in report.hidden_projects:
        org = model.Group.get(change.pkg.owner_org)
        out.append('project {}: Private, led by hidden organization {}: '
                   'move it to a visible lead organization or delete it '
                   '(not changed)'.format(change.pkg.name,
                                          org.name if org else '?'))
    out.append(
        '{}Datasets unlinked from projects: {}. Papers changed: {} ({} '
        'links). Projects made Public: {}. Projects led by hidden '
        'organizations, left for a sysadmin: {}. Failed: {}. Mails sent: '
        '{}.'.format(
            'Dry run, nothing changed. ' if dry_run else '',
            len(report.datasets), len(report.papers),
            sum(len(c.removed) for c in report.papers),
            len(report.projects), len(report.hidden_projects),
            len(report.failures), report.mails))
    return out


def _status(change: Change, dry_run: bool) -> str:
    if dry_run:
        return ' (dry run)'
    return ' FAILED: {}'.format(change.error) if change.error else ''
