# encoding: utf-8
"""``ckan rewi-seed``: demo data for development, staging and CI.

- ``demo [--reset] [--no-warehouse] [--no-boundaries]``: create the demo
  portal of :mod:`seed.plan` (``make seed``). Idempotent; ``--reset``
  purges everything the plan owns first.
- ``tokens [--output FILE]``: issue one API token per demo user as JSON,
  for the end-to-end suite (``REWI_E2E_TOKENS=FILE pytest tests/e2e``).
- ``plan``: print what ``demo`` would create and which states the 5/3
  rule releases, without touching anything.

Every command except ``plan`` refuses to run unless
``rewi.seed.enabled = true``, which only the dev and staging overlays and
CI set.
"""
import json
import sys

import click

from ckanext.rewi_schemas.seed import builder, plan


@click.group(name='rewi-seed', short_help='REWI demo data (dev/CI only)')
def rewi_seed():
    pass


def _refuse(exc: Exception) -> None:
    click.secho(str(exc), fg='red', err=True)
    sys.exit(2)


@rewi_seed.command()
@click.option('--reset', is_flag=True,
              help='Purge every seeded record first, then recreate.')
@click.option('--no-warehouse', is_flag=True,
              help='Skip the catalog sync and mart refresh.')
@click.option('--no-boundaries', is_flag=True,
              help='Do not load the Census state layer when it is missing.')
def demo(reset, no_warehouse, no_boundaries):
    """Create the demo organizations, users, projects, papers, datasets,
    grants and requests."""
    try:
        seeder = builder.Seeder(echo=lambda text: click.echo('- ' + text))
        summary = seeder.run(reset=reset, warehouse=not no_warehouse,
                             boundaries=not no_boundaries)
    except builder.SeedRefused as exc:
        _refuse(exc)
        return
    for line in summary.lines():
        click.echo(line)
    if summary.generated_passwords:
        click.secho('No {}* in the environment: generated passwords for the '
                    'new users (shown once):'.format(
                        builder.DEFAULT_PASSWORD_ENV), fg='yellow')
        for name, password in sorted(summary.generated_passwords.items()):
            click.echo('  {:16} {}'.format(name, password))
    click.echo('Released states (5/3 rule, once the marts are refreshed): '
               '{}'.format(', '.join(sorted(plan.EXPECTED_RELEASED))))


@rewi_seed.command()
@click.option('--output', type=click.Path(dir_okay=False, writable=True),
              help='Write the JSON here (mode 600) instead of stdout.')
@click.option('--name', default=builder.TOKEN_NAME, show_default=True,
              help='Token name; earlier tokens of this name are revoked.')
def tokens(output, name):
    """Issue API tokens for the demo users (JSON {user: token})."""
    try:
        issued = builder.issue_tokens(name)
    except builder.SeedRefused as exc:
        _refuse(exc)
        return
    text = json.dumps(issued, indent=2, sort_keys=True)
    if not output:
        click.echo(text)
        return
    import os
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as handle:
        handle.write(text + '\n')
    click.echo('{} tokens written to {}'.format(len(issued), output))


@rewi_seed.command(name='plan')
def show_plan():
    """Print the demo plan (no changes)."""
    click.echo('organizations: {}'.format(', '.join(o.name
                                                    for o in plan.ORGS)))
    for user in plan.USERS:
        click.echo('user {:14} {}'.format(user.name, 'sysadmin'
               if user.sysadmin else ', '.join('{}={}'.format(o, r)
                                              for o, r in user.memberships)
               or 'no organization'))
    click.echo('projects: {}  datasets: {}  papers: {}'.format(
        len(plan.projects()), len(plan.datasets()), len(plan.PAPERS)))
    for tier in plan.TIERS:
        click.echo('matrix {:9} {}'.format(tier, plan.MATRIX_DATASETS[tier]))
    for state in plan.SYNTHETIC_STATES:
        studies = [s for s in plan.SYNTHETIC_STUDIES if s.state == state]
        click.echo('{} {} studies, {} owners, {} counting -> {}'.format(
            state, len(studies), len({s.org for s in studies}),
            sum(1 for s in studies if s.aggregate_ok),
            'released' if state in plan.EXPECTED_RELEASED else 'suppressed'))


def get_commands():
    return [rewi_seed]
