# encoding: utf-8
"""``ckan rewi-dcat``: crosswalk documentation and harvest-source setup.

- ``crosswalk-doc OUTPUT`` renders crosswalk.yaml to Markdown. Component
  ``docs`` commits the result as docs/developer/dcat-crosswalk.md;
  ``--check`` fails when the committed file is stale (for CI).
- ``add-source URL TITLE`` creates a harvest source together with the
  sysadmin-owned organization "Harvested – <title>" that owns its records
  (architecture.md section 9).
"""
import os
import re
import sys

import click

from ckanext.rewi_schemas.dcat import crosswalk

HARVESTED_ORG_PREFIX = 'Harvested – '
SOURCE_TYPES = ('dcat_rdf', 'dcat_json')
FREQUENCIES = ('MANUAL', 'MONTHLY', 'WEEKLY', 'BIWEEKLY', 'DAILY', 'ALWAYS')


@click.group(name='rewi-dcat', short_help='REWI DCAT crosswalk and harvesting')
def rewi_dcat():
    """DCAT publishing, harvesting and crosswalk (R14)."""


@rewi_dcat.command('crosswalk-doc')
@click.argument('output', type=click.Path(dir_okay=False))
@click.option('--check', is_flag=True,
              help='Do not write; exit 1 if OUTPUT differs from the render.')
def crosswalk_doc(output, check):
    """Render crosswalk.yaml as Markdown into OUTPUT."""
    text = crosswalk.render_markdown(crosswalk.load())
    if check:
        try:
            with open(output, encoding='utf-8') as fh:
                current = fh.read()
        except OSError:
            current = None
        if current != text:
            click.echo('{} is out of date; run `ckan rewi-dcat crosswalk-doc '
                       '{}`'.format(output, output), err=True)
            sys.exit(1)
        click.echo('{} is up to date'.format(output))
        return
    directory = os.path.dirname(os.path.abspath(output))
    os.makedirs(directory, exist_ok=True)
    with open(output, 'w', encoding='utf-8') as fh:
        fh.write(text)
    click.echo('Wrote {}'.format(output))


def org_name_for(title):
    """URL name of the "Harvested – <title>" organization."""
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    return ('harvested-' + slug)[:100].rstrip('-')


def _context():
    """A fresh site-user context per action call: CKAN keeps an auth audit
    list in the context, so one dict must not be shared between calls."""
    import ckan.plugins.toolkit as tk
    site_user = tk.get_action('get_site_user')({'ignore_auth': True}, {})
    return {'user': site_user['name'], 'ignore_auth': True}


def ensure_harvest_org(title):
    """The organization owning a source's records, created if missing."""
    import ckan.plugins.toolkit as tk
    name = org_name_for(title)
    try:
        return tk.get_action('organization_show')(_context(), {'id': name})
    except tk.ObjectNotFound:
        return tk.get_action('organization_create')(_context(), {
            'name': name,
            'title': HARVESTED_ORG_PREFIX + title,
            'description': (
                'Metadata harvested from {}. These records are republished '
                'as public, unvalidated metadata; the data stays at the '
                'source.'.format(title)),
        })


@rewi_dcat.command('add-source')
@click.argument('url')
@click.argument('title')
@click.option('--type', 'source_type', type=click.Choice(SOURCE_TYPES),
              default='dcat_rdf', show_default=True,
              help='dcat_rdf for DCAT-AP / DCAT-US 3 RDF, dcat_json for '
                   'DCAT-US 1.1 data.json.')
@click.option('--frequency', type=click.Choice(FREQUENCIES),
              default='WEEKLY', show_default=True)
@click.option('--rdf-format', default=None,
              help='Force an RDF format (turtle, xml, json-ld, ...) for '
                   'dcat_rdf sources that send a wrong Content-Type.')
def add_source(url, title, source_type, frequency, rdf_format):
    """Create a harvest source and its "Harvested – TITLE" organization."""
    import json
    import ckan.plugins.toolkit as tk
    org = ensure_harvest_org(title)
    config = json.dumps({'rdf_format': rdf_format}) if rdf_format else ''
    source = tk.get_action('harvest_source_create')(_context(), {
        'name': org_name_for(title),
        'title': title,
        'url': url,
        'source_type': source_type,
        'frequency': frequency,
        'owner_org': org['id'],
        'config': config,
    })
    click.echo('Created harvest source {} ({}) owned by {}'.format(
        source['name'], source_type, org['title']))
    click.echo('Queue a run with `ckan harvester job {}`; ckan-cron starts it '
               'within 15 minutes (`ckan harvester run`), or run it in the '
               'foreground with `ckan harvester run-test {}`.'.format(
                   source['name'], source['name']))


def get_commands():
    return [rewi_dcat]
