# encoding: utf-8
"""``ckan rewi-theme``: maintenance commands of the theme.

- ``ensure-pages [--overwrite]``: create the ckanext-pages pages the header
  and footer link to (/pages/about, /pages/tiers) from ``theme/pages/*.md``
  when they are missing; ``--overwrite`` resets them to the shipped text.
"""
import sys

import click


@click.group(name='rewi-theme', short_help='REWI theme maintenance')
def rewi_theme():
    pass


@rewi_theme.command(name='ensure-pages')
@click.option('--overwrite', is_flag=True,
              help='Replace existing pages with the shipped text.')
def ensure_pages(overwrite):
    """Create the About and Data sharing tiers pages if missing."""
    from ckanext.rewi_schemas.theme import pages
    try:
        result = pages.ensure_pages(overwrite=overwrite)
    except RuntimeError as exc:
        click.secho(str(exc), fg='red', err=True)
        sys.exit(2)
    for name, action in sorted(result.items()):
        click.echo('/pages/{:20} {}'.format(name, action))


def get_commands():
    return [rewi_theme]
