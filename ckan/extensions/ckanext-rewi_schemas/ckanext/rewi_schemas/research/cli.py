# encoding: utf-8
"""``ckan rewi-papers import --csv FILE --org NAME``: add papers from a CSV.

The CSV format is described in papers_csv.py. Every row is checked first;
with any bad row nothing is created unless ``--skip-invalid`` is given, so a
half-imported file never has to be untangled by hand.

A row whose DOI is already in the portal is skipped (reported, not an
error), so the same file can be run again after fixing a few rows.

Papers are created as the site user, owned by ``--org`` (architecture.md
7.2: the sysadmin-owned "REWI Library" organization for imported papers).
Each still goes through package_create's full validation, including DOI
normalisation and the project and dataset link checks.
"""
import sys
from typing import Any, Dict, List

import ckan.model as model
import click
from ckan.plugins import toolkit

from ckanext.rewi_schemas.research import config as cfg
from ckanext.rewi_schemas.research import links, papers_csv


@click.group(name='rewi-papers', short_help='REWI papers')
def rewi_papers():
    pass


def _site_context() -> Dict[str, Any]:
    site_user = toolkit.get_action('get_site_user')({'ignore_auth': True}, {})
    return {'model': model, 'session': model.Session,
            'user': site_user['name'], 'ignore_auth': True}


def unique_name(title: str, year: str) -> str:
    """A free dataset name for a paper: slug of title and year, with -2,
    -3, ... appended while the name is taken."""
    base = papers_csv.slugify(title, year)
    name, suffix = base, 1
    while model.Package.get(name) is not None:
        suffix += 1
        name = '{}-{}'.format(base[:95], suffix)
    return name


def _resolve(refs: List[str], getter, label: str, errors: List[str]
             ) -> List[str]:
    ids = []
    for ref in refs:
        pkg = getter(ref)
        if pkg is None:
            errors.append('unknown {}: {}'.format(label, ref))
        elif pkg.id not in ids:
            ids.append(pkg.id)
    return ids


def prepare(row: papers_csv.Row, org_id: str) -> papers_csv.Row:
    """Resolve the row's project and dataset references to ids."""
    paper = dict(row.paper)
    errors = list(row.errors)
    paper['research_projects'] = _resolve(
        paper.get('research_projects', []), links.get_project, 'project',
        errors)
    paper['related_datasets'] = _resolve(
        paper.get('related_datasets', []), links.get_dataset, 'dataset',
        errors)
    paper.update({'type': cfg.PAPER, 'owner_org': org_id,
                  'rewi_access_tier': 'public'})
    return row._replace(paper=paper, errors=errors)


@rewi_papers.command(name='import')
@click.option('--csv', 'csv_path', required=True,
              type=click.Path(exists=True, dir_okay=False),
              help='CSV with columns ' + ', '.join(papers_csv.COLUMNS))
@click.option('--org', 'org_ref', required=True,
              help='Organization (name or id) that will own the papers')
@click.option('--dry-run', is_flag=True,
              help='Check the file and report; create nothing')
@click.option('--skip-invalid', is_flag=True,
              help='Create the valid rows even if some rows are invalid')
def import_papers(csv_path, org_ref, dry_run, skip_invalid):
    """Create papers from a CSV file."""
    org = links.get_organization(org_ref)
    if org is None:
        raise click.ClickException('No organization {!r}'.format(org_ref))
    try:
        with open(csv_path, encoding='utf-8-sig', newline='') as stream:
            rows = [prepare(row, org.id)
                    for row in papers_csv.read_rows(stream)]
    except papers_csv.CsvFormatError as exc:
        raise click.ClickException(str(exc)) from exc

    invalid = [row for row in rows if row.errors]
    for row in invalid:
        click.secho('line {}: {}'.format(row.line, '; '.join(row.errors)),
                    fg='red', err=True)
    if invalid and not skip_invalid:
        raise click.ClickException(
            '{} of {} rows are invalid; nothing was created. Fix them or '
            'use --skip-invalid.'.format(len(invalid), len(rows)))

    created = skipped = failed = 0
    context = _site_context()
    for row in rows:
        if row.errors:
            continue
        doi = row.paper.get('doi')
        existing = links.paper_with_doi(doi, None) if doi else None
        if existing is not None:
            click.echo('line {}: skipped, DOI {} is already /paper/{}'.format(
                row.line, doi, existing.name))
            skipped += 1
            continue
        if dry_run:
            click.echo('line {}: ok ({})'.format(row.line, row.paper['title']))
            continue
        paper = dict(row.paper, name=unique_name(
            row.paper['title'], row.paper.get('year', '')))
        try:
            toolkit.get_action('package_create')(dict(context), paper)
        except toolkit.ValidationError as exc:
            click.secho('line {}: {}'.format(row.line, exc.error_summary),
                        fg='red', err=True)
            failed += 1
            continue
        click.echo('line {}: created /paper/{}'.format(row.line,
                                                       paper['name']))
        created += 1

    click.echo('{} created, {} skipped (DOI already present), {} failed, '
               '{} invalid{}.'.format(created, skipped, failed, len(invalid),
                                       ' (dry run)' if dry_run else ''))
    if failed:
        sys.exit(1)


@click.group(name='rewi-research', short_help='REWI research projects')
def rewi_research():
    pass


@rewi_research.command(name='reindex-projects')
def reindex_projects():
    """Reindex every project, so its taxa, states and taxon groups match
    its datasets (rollup.py).

    Not needed day to day: creating, editing, moving or deleting a dataset
    reindexes the projects concerned at once (research/rollup.py). Run it
    after an upgrade that changes the roll-up, or after bulk changes made
    straight in the database. Each project costs one package_show and one
    small database query.
    """
    from ckan.lib.search import rebuild
    ids = [row.id for row in model.Session.query(model.Package.id).filter(
        model.Package.type == cfg.PROJECT,
        model.Package.state == 'active')]
    failed = 0
    for package_id in ids:
        try:
            rebuild(package_id)
        except Exception as exc:  # one bad record must not stop the rest
            failed += 1
            click.echo('{}: {}'.format(package_id, exc), err=True)
    click.echo('Reindexed {} projects ({} failed).'.format(
        len(ids) - failed, failed))
    if failed:
        sys.exit(1)


@rewi_research.command(name='sever-private-links')
@click.option('--dry-run', is_flag=True,
              help='Only report what would change.')
def sever_private_links(dry_run):
    """Upgrade step (architecture.md 7.2): remove links between Private
    datasets and research projects or papers, and make Private projects of
    visible organizations Public. Projects led by hidden organizations are
    listed for a sysadmin, not changed. Writes one rewi_audit row per
    change and mails each organization's Administrators. Safe to run
    again: a second run finds nothing to do."""
    from ckanext.rewi_schemas.research import sever
    report = sever.run(dry_run=dry_run)
    for line in sever.summary(report, dry_run):
        click.echo(line)
    if report.failures:
        sys.exit(1)


@click.group(name='rewi-doi', short_help='REWI DOIs (DataCite)')
def rewi_doi():
    pass


@rewi_doi.command(name='sync')
@click.option('--all', 'everything', is_flag=True,
              help='Send every draft and published DOI, not only those '
                   'waiting after a failed or skipped update.')
def doi_sync(everything):
    """Send DOI metadata to DataCite: retries updates that failed or were
    never run (nightly cron). Does nothing while rewi.doi.enabled is off."""
    from ckanext.rewi_schemas.research import minting
    if not minting.enabled():
        click.echo('DOI minting is off (rewi.doi.enabled); nothing to do.')
        return
    query = model.Session.query(minting.MintedDoi).filter(
        minting.MintedDoi.state.in_([minting.DRAFT, minting.FINDABLE]))
    if not everything:
        query = query.filter(minting.MintedDoi.sync_pending.is_(True))
    ids = [row.package_id for row in query]
    failed = 0
    for package_id in ids:
        error = minting.sync(package_id)
        if error:
            failed += 1
            click.echo('{}: {}'.format(package_id, error), err=True)
    click.echo('Synced {} DOIs ({} failed).'.format(len(ids) - failed,
                                                    failed))
    if failed:
        sys.exit(1)


@rewi_doi.command(name='status')
def doi_status():
    """List every DOI the portal minted, with its state, and flag drift: a
    published DOI whose record is gone, private or waiting to sync."""
    from ckanext.rewi_schemas.research import minting
    rows = model.Session.query(minting.MintedDoi).order_by(
        minting.MintedDoi.created).all()
    drift = 0
    for row in rows:
        pkg = model.Package.get(row.package_id)
        notes = []
        if row.state == minting.FINDABLE:
            if pkg is None or pkg.state != 'active':
                notes.append('record deleted: withdraw the DOI')
            elif pkg.private:
                notes.append('record private: withdraw the DOI')
        if row.sync_pending:
            notes.append('sync pending: {}'.format(row.last_error or
                                                   'queued'))
        drift += bool(notes)
        click.echo('{}  {:10}  {}/{}{}'.format(
            row.doi, row.state, row.package_type,
            pkg.name if pkg is not None else row.package_id,
            '  ! ' + '; '.join(notes) if notes else ''))
    click.echo('{} DOIs, {} need attention.'.format(len(rows), drift))


def get_commands():
    return [rewi_papers, rewi_research, rewi_doi]
