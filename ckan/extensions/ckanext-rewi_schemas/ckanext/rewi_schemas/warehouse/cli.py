# encoding: utf-8
"""``ckan rewi-warehouse``: operate the Wildlife Evidence Warehouse.

- ``upgrade [--revision heads]`` / ``downgrade REVISION`` / ``status``:
  the Warehouse's own alembic history, run as wh_owner (the ckan service
  runs ``upgrade`` on start, ckan/docker-entrypoint.d/10-rewi-config.sh);
- ``load-boundaries``: download (sha256-checked) and load the state,
  county, ecoregion and BCR boundaries;
- ``seed-facilities --uswtdb --uspvdb``: opt-in facility seeding from the
  USGS databases (public domain; cite them);
- ``rebuild [--package ID]``: replay the latest succeeded load(s) from the
  input archive;
- ``sync-catalog [--full] [--dry-run] [--package ID]``: re-mirror CKAN
  metadata (nightly with ``--full``, which also retracts purged datasets,
  withdraws loaded datasets that are no longer contributed or are under
  embargo, and queues eligible ones that are not loaded; ``--dry-run``
  only counts them);
- ``prune-archive [--dry-run]``: keep the current and previous load's
  inputs per package (nightly);
- ``promote ID``: run the promotion of one dataset now (operators, tests).
"""
import sys

import click

from ckanext.rewi_schemas.warehouse import boundaries, db, loader, migrate
from ckanext.rewi_schemas.warehouse import config as wh_config


@click.group(name='rewi-warehouse',
             short_help='REWI Wildlife Evidence Warehouse')
def rewi_warehouse():
    pass


def _attributes():
    settings = wh_config.settings()
    return {'rewi_boundaries_path': settings.boundaries_root}


@rewi_warehouse.command()
@click.option('--revision', default='heads', show_default=True,
              help='Target revision.')
def upgrade(revision):
    """Apply Warehouse migrations (as wh_owner)."""
    migrate.upgrade(revision=revision, attributes=_attributes())
    click.echo('rewi_evidence at {}'.format(
        ', '.join(migrate.current_heads()) or 'base'))


@rewi_warehouse.command()
@click.argument('revision')
@click.confirmation_option(prompt='This drops Warehouse data. Continue?')
def downgrade(revision):
    """Revert Warehouse migrations to REVISION (e.g. base)."""
    migrate.downgrade(revision, attributes=_attributes())
    click.echo('rewi_evidence at {}'.format(
        ', '.join(migrate.current_heads()) or 'base'))


@rewi_warehouse.command()
def status():
    """Show migration and load status."""
    import sqlalchemy as sa
    current = migrate.current_heads()
    heads = migrate.script_heads()
    click.echo('migrations: {} (heads: {}){}'.format(
        ', '.join(current) or 'base', ', '.join(heads),
        '' if sorted(current) == sorted(heads) else '  <- run upgrade'))
    with db.get_engine('loader').connect() as conn:
        for status_name, count in conn.execute(sa.text(
                'SELECT status, count(*) FROM lineage.load_run GROUP BY 1 '
                'ORDER BY 1')):
            click.echo('loads {}: {}'.format(status_name, count))
        for table in ('core.us_state', 'core.us_county',
                      'core.ecoregion_l3', 'core.bcr', 'core.facility'):
            click.echo('{}: {} rows'.format(table, conn.execute(sa.text(
                'SELECT count(*) FROM {}'.format(table))).scalar()))


@rewi_warehouse.command(name='load-boundaries')
@click.option('--layer', 'layers', multiple=True,
              type=click.Choice(boundaries.ORDER),
              help='Only these layers (default: every layer with a source).')
@click.option('--file', 'local_file', type=click.Path(exists=True,
                                                     dir_okay=False),
              help='Load this zip instead of downloading (one --layer).')
@click.option('--url', help='Override the download URL (one --layer).')
@click.option('--sha256', help='Expected sha256 of --url or --file.')
@click.option('--srid', type=int,
              help='Coordinate system when the .prj is not recognised.')
def load_boundaries(layers, local_file, url, sha256, srid):
    """Download (sha256-checked) and load the reference boundaries."""
    settings = wh_config.settings()
    directory = settings.boundaries_root
    layers = list(layers) or list(boundaries.ORDER)
    if (local_file or url) and len(layers) != 1:
        raise click.UsageError('--file and --url need exactly one --layer')
    engine = db.get_engine('loader')
    failed = False
    for layer in layers:
        source = boundaries.SOURCES[layer]
        if layer == 'bcr':
            source = boundaries.with_overrides(
                source, wh_config.get(wh_config.PREFIX + 'bcr_url'),
                wh_config.get(wh_config.PREFIX + 'bcr_sha256'))
        source = boundaries.with_overrides(source, url, sha256)
        try:
            if local_file:
                path = local_file
                if source.sha256 and boundaries.sha256_of(path) != \
                        source.sha256:
                    raise boundaries.BoundaryError(
                        '{} does not match the expected sha256'.format(path))
            elif not source.url:
                click.secho('{}: skipped, no source configured ({})'.format(
                    layer, 'set rewi.warehouse.bcr_url and bcr_sha256, or '
                    'pass --file'), fg='yellow')
                continue
            else:
                path = boundaries.fetch(source, directory)
            with engine.begin() as conn:
                count = boundaries.load_file(conn, source, path, srid)
            click.echo('{}: {} rows ({})'.format(layer, count,
                                                 source.licence))
        except boundaries.BoundaryError as exc:
            failed = True
            click.secho('{}: {}'.format(layer, exc), fg='red')
    if failed:
        sys.exit(1)


@rewi_warehouse.command(name='seed-facilities')
@click.option('--uswtdb', is_flag=True, help='USGS US Wind Turbine Database.')
@click.option('--uspvdb', is_flag=True,
              help='USGS US Large-Scale Solar Photovoltaic Database.')
@click.option('--state', 'states', multiple=True,
              help='Only these states (USPS codes).')
@click.option('--file', 'files', multiple=True, type=(str, click.Path(
    exists=True, dir_okay=False)), help='SOURCE PATH: use a downloaded zip.')
def seed_facilities(uswtdb, uspvdb, states, files):
    """Seed core.facility from USWTDB / USPVDB (opt-in)."""
    from ckanext.rewi_schemas.warehouse import seeding
    which = [name for name, wanted in (('uswtdb', uswtdb),
                                       ('uspvdb', uspvdb)) if wanted]
    if not which:
        raise click.UsageError('Choose --uswtdb and/or --uspvdb.')
    click.echo('Licence: ' + seeding.LICENCE_NOTE)
    urls = {name: wh_config.get(wh_config.PREFIX + name + '_url')
            for name in which}
    results = seeding.seed(db.get_engine('loader'), which, urls,
                           [s.upper() for s in states] or None, dict(files))
    for source, stats in results.items():
        click.echo('{}: {} written, {} kept (registered by a REWI package)'
                   .format(source, stats['written'], stats['skipped']))


@rewi_warehouse.command()
@click.option('--package', 'package_id', help='Dataset id or name.')
def rebuild(package_id):
    """Replay the latest succeeded load(s) from the input archive."""
    from ckanext.rewi_schemas.warehouse import jobs
    outcome = jobs.rebuild(package_id)
    for pid, result in sorted(outcome.items()):
        click.echo('{}: {}'.format(pid, result))
    if any(str(r).startswith('failed') for r in outcome.values()):
        sys.exit(1)


@rewi_warehouse.command(name='sync-catalog')
@click.option('--full', is_flag=True,
              help='Every record; retract what CKAN no longer has, withdraw '
                   'loaded datasets that are no longer contributed or are '
                   'under embargo, and queue eligible ones not loaded yet.')
@click.option('--dry-run', is_flag=True,
              help='Write nothing; print how many datasets --full would '
                   'retract, withdraw and promote.')
@click.option('--package', 'package_ids', multiple=True)
def sync_catalog(full, dry_run, package_ids):
    """Re-mirror CKAN metadata into catalog.*."""
    from ckanext.rewi_schemas.warehouse import jobs
    if dry_run:
        plan = jobs.sync_catalog(list(package_ids) or None, full=True,
                                 dry_run=True)
        click.echo('dry run: ' + ', '.join(
            '{}: {}'.format(k, v) for k, v in plan.items()))
        return
    stats = jobs.sync_catalog(list(package_ids) or None, full=full)
    click.echo(', '.join('{}: {}'.format(k, v) for k, v in stats.items()))
    if stats.get('failed'):
        sys.exit(1)


@rewi_warehouse.command(name='prune-archive')
@click.option('--dry-run', is_flag=True)
def prune_archive(dry_run):
    """Keep only the current and previous load's inputs per package."""
    removed = loader.prune_archive(db.get_engine('loader'),
                                   wh_config.settings(), dry_run=dry_run)
    for path in removed:
        click.echo(('would remove ' if dry_run else 'removed ') + path)
    click.echo('{} archived load(s) {}'.format(
        len(removed), 'to remove' if dry_run else 'removed'))


@rewi_warehouse.command()
@click.argument('package_id')
def promote(package_id):
    """Promote one dataset now, at its current fingerprint."""
    from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint
    from ckanext.rewi_schemas.warehouse import jobs
    pkg = jobs.show_package(package_id)
    if pkg is None:
        raise click.ClickException('No dataset {}'.format(package_id))
    result = jobs.promote_package(pkg['id'], compute_fingerprint(pkg),
                                  force=True)
    if result is None:
        raise click.ClickException(
            'Nothing promoted: the dataset has no successful package '
            'validation of its current files, is not contributed to the '
            'Evidence Warehouse, is under embargo, or is not a warehoused '
            'type.')
    click.echo('load {}: {} {}'.format(result['load_id'], result['status'],
                                       result['row_counts']))
    if result['status'] != 'succeeded':
        click.echo(result.get('error') or '')
        sys.exit(1)


@rewi_warehouse.group(name='analyst-logins')
def analyst_logins():
    """Outside analysts' Warehouse logins (architecture.md 6.7)."""


@analyst_logins.command(name='sync')
def analyst_logins_sync():
    """Nightly: expire grants, drop ended and stray logins, retry failed
    steps, notify organizations, warn analysts, clean extracts."""
    from ckanext.rewi_schemas.warehouse.analysts import sync
    result = sync.sync()
    for key in sorted(result):
        click.echo('{}: {}'.format(key, result[key]))
    if result.get('drop_failures') or result.get('gatekeeper') != 'ok':
        sys.exit(1)


@analyst_logins.command(name='list')
def analyst_logins_list():
    """The wha_ logins in the database (needs the provisioner URL)."""
    from ckanext.rewi_schemas.warehouse.analysts import gatekeeper
    for row in gatekeeper.list_logins(gatekeeper.engine()):
        click.echo('{role_name}\tvalid until {valid_until}\t'
                   '{sessions} session(s)'.format(**row))


def get_commands():
    return [rewi_warehouse]
