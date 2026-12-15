# encoding: utf-8
"""``ckan rewi-access``: nightly housekeeping (architecture.md 5.4, 6.5).

- ``expire``: record expired grants, expire undecided requests after
  ``rewi.access.request_expiry_days`` and send the reminders
  ``rewi.access.reminder_days`` before a grant ends (see lifecycle.py);
- ``lift-embargoes``: record the embargoes whose date has come, queue
  their Warehouse promotion and remind owners
  ``rewi.access.embargo_reminder_days`` before the date (see
  embargo_lift.py);
- ``reconcile-activity``: re-label the activities of every PRIVATE dataset
  ``member-<org>``, catching anything the synchronous re-label missed;
- ``verify-user <name>``: activate a self-registered account that is
  still waiting for its email verification (verification.py), e.g. when
  mail could not be delivered;
- ``reclean-spatial``: re-clean and re-generalise every stored study area
  (see study_area.py). Run once after upgrading, and after changing the
  generalisation rules; not part of the nightly cron.

``expire``, ``lift-embargoes`` and ``reconcile-activity`` are idempotent
and safe to run at any time; deploy/cron runs them daily.
"""
import click

from ckanext.rewi_schemas.access import audit, lifecycle, study_area


@click.group(name='rewi-access', short_help='REWI access tiers and grants')
def rewi_access():
    pass


@rewi_access.command(name='expire')
def expire():
    """Expire grants and requests and send reminders."""
    result = lifecycle.expire()
    for key, value in result.items():
        click.echo('{}: {}'.format(key, value))


@rewi_access.command(name='lift-embargoes')
def lift_embargoes():
    """Record ended embargoes, queue promotions and send reminders."""
    from ckanext.rewi_schemas.access import embargo_lift
    for key, value in embargo_lift.lift_embargoes().items():
        click.echo('{}: {}'.format(key, value))


@rewi_access.command(name='reconcile-activity')
def reconcile_activity():
    """Restrict the activities of private datasets to their organization."""
    count = audit.reconcile_activity()
    click.echo('re-labelled activities: {}'.format(count))


@rewi_access.command(name='reclean-spatial')
@click.option('--dry-run', is_flag=True,
              help='Count what would change without writing.')
def reclean_spatial(dry_run):
    """Re-clean and re-generalise every dataset and project study area."""
    for key, value in study_area.reclean_all(dry_run=dry_run).items():
        click.echo('{}: {}'.format(key, value))


@rewi_access.command(name='verify-user')
@click.argument('name')
def verify_user(name):
    """Activate a pending self-registered account by hand."""
    from ckanext.rewi_schemas.access import verification
    if verification.activate(name):
        click.echo('activated: {}'.format(name))
    else:
        raise click.ClickException(
            '{} is not a pending account'.format(name))


def get_commands():
    return [rewi_access]
