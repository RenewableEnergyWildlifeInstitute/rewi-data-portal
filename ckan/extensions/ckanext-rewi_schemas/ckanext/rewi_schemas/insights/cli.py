# encoding: utf-8
"""``ckan rewi-insights``: build and refresh the insights marts.

- ``refresh-marts [--recreate | --if-stale]``: REFRESH ... CONCURRENTLY
  every mart in dependency order as wh_owner (nightly at 03:00 UTC from
  cron, architecture.md 12.3). The marts are created first when they are
  missing or were built from other SQL or thresholds; ``--recreate`` forces
  that, and ``--if-stale`` does only that (the container start runs it, so
  a fresh deployment has marts before the first nightly refresh);
- ``status``: what the marts were built with and how many rows each has;
- ``render-sql``: print the SQL ``--recreate`` would run (for review).
"""
import sys

import click

from ckanext.rewi_schemas.insights import marts
from ckanext.rewi_schemas.insights import config as cfg


@click.group(name='rewi-insights', short_help='REWI insights marts')
def rewi_insights():
    pass


@rewi_insights.command(name='refresh-marts')
@click.option('--recreate', is_flag=True,
              help='Drop and recreate every mart instead of refreshing.')
@click.option('--if-stale', 'if_stale', is_flag=True,
              help='Only build marts that are missing or outdated; leave '
                   'up-to-date marts alone.')
def refresh_marts(recreate, if_stale):
    """Refresh (or recreate) the mart.* views as wh_owner."""
    from ckanext.rewi_schemas.insights import jobs
    from ckanext.rewi_schemas.warehouse import db
    if recreate and if_stale:
        raise click.UsageError('--recreate and --if-stale exclude each other')
    try:
        result = jobs.refresh_marts(recreate=recreate, only_if_stale=if_stale)
    except db.WarehouseNotConfigured as exc:
        click.secho('Warehouse not configured: {}'.format(exc), fg='red',
                    err=True)
        sys.exit(2)
    if result['action'] == 'none':
        click.echo('Marts are up to date; nothing to build.')
    elif result['action'] == 'recreate':
        click.echo('Marts recreated ({}): {}'.format(
            result['reason'], ', '.join(result['views'])))
    else:
        for view in result['views']:
            click.echo('{:40} {:8.2f}s'.format(view, result['seconds'][view]))
    click.echo('sql hash {}'.format(result['sql_hash'][:12]))


@rewi_insights.command()
def status():
    """Show build info and row counts of the marts."""
    from ckanext.rewi_schemas.warehouse import db
    info = marts.status(db.get_engine('owner'))
    if not info['built']:
        click.echo('marts: not built (run `ckan rewi-insights '
                   'refresh-marts`)')
    else:
        settings = cfg.settings()
        current = marts.template_hash(marts.load_templates(), settings)
        click.echo('marts: built {} refreshed {} (min_studies={}, '
                   'min_owners={}){}'.format(
                       info['created_at'], info['refreshed_at'],
                       info['min_studies'], info['min_owners'],
                       '' if info['sql_hash'] == current
                       else '  <- SQL or thresholds changed; next refresh '
                            'recreates'))
    for view, count in info['views'].items():
        click.echo('{:40} {}'.format(view, 'missing' if count is None
                                     else '{} rows'.format(count)))


@rewi_insights.command(name='render-sql')
def render_sql():
    """Print the rendered mart SQL."""
    for f in marts.render(cfg.settings()):
        click.echo('-- ===== {} =====\n{}'.format(f.name, f.sql))


def get_commands():
    return [rewi_insights]
