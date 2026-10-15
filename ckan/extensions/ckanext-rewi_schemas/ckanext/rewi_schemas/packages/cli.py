# encoding: utf-8
"""``ckan rewi-types``: inspect and check the package-type registry.

- ``list``: every loaded type, its roles and where it came from, plus any
  type that failed to load and why;
- ``reload``: re-scan all sources in this process and report the result.
  Web and worker processes keep their own registry until restarted;
- ``validate-examples``: validate each type's ``example/`` as a package.
  Exits non-zero on any failure or load error, so CI can run it.
"""
import sys

import click

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import validation


@click.group(name='rewi-types', short_help='REWI data-package types')
def rewi_types():
    pass


def _echo_registry():
    for key in registry.type_keys():
        ptype = registry.get_type(key)
        click.secho('{} ({})'.format(ptype.key, ptype.version), bold=True)
        click.echo('  {}'.format(ptype.title))
        click.echo('  source: {} {}'.format(ptype.source, ptype.base_dir))
        click.echo('  warehouse: {}'.format(
            ptype.warehouse['mapping'] if ptype.warehouse else 'none'))
        for spec in ptype.resources.values():
            click.echo('  - {}{} [{}]'.format(
                spec.role, '' if spec.required else ' (optional)',
                ', '.join(spec.formats)))
    for path, error in sorted(registry.LOAD_ERRORS.items()):
        click.secho('SKIPPED {}: {}'.format(path, error), fg='red')


@rewi_types.command(name='list')
def list_types():
    """List loaded package types."""
    registry.ensure_loaded()
    _echo_registry()


@rewi_types.command()
def reload():
    """Re-scan package-type sources."""
    registry.load_registry()
    _echo_registry()
    click.echo('Restart web and worker processes to pick up changes there.')


@rewi_types.command(name='validate-examples')
@click.argument('keys', nargs=-1)
def validate_examples(keys):
    """Validate each type's example/ (all types, or KEYS)."""
    registry.ensure_loaded()
    failed = bool(registry.LOAD_ERRORS)
    for path, error in sorted(registry.LOAD_ERRORS.items()):
        click.secho('LOAD ERROR {}: {}'.format(path, error), fg='red')
    for key in keys or registry.type_keys():
        ptype = registry.get_type(key)
        if ptype is None:
            click.secho('{}: unknown type'.format(key), fg='red')
            failed = True
            continue
        report = validation.validate_example(ptype, registry.CHECKS)
        ok = report['status'] == validation.SUCCESS
        click.secho('{}: {}'.format(key, report['status']),
                    fg='green' if ok else 'red')
        for issue in report['errors']:
            click.echo('  error: {}'.format(issue['note']))
        for task in report['tasks']:
            for err in task['errors'][:10]:
                click.echo('  {}: {} {}'.format(
                    task['role'], err.get('type'), err.get('note', '')))
        failed = failed or not ok
    sys.exit(1 if failed else 0)


def get_commands():
    return [rewi_types]
