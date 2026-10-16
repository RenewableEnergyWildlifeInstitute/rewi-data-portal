# encoding: utf-8
"""``ckan rewi-access``: nightly housekeeping (architecture.md 5.4, 6.5).

- ``expire``: record expired grants, expire undecided requests after
  ``rewi.access.request_expiry_days`` and send the reminders
  ``rewi.access.reminder_days`` before a grant ends (see lifecycle.py);
- ``reconcile-activity``: re-label the activities of every PRIVATE dataset
  ``member-<org>``, catching anything the synchronous re-label missed.

Both are idempotent and safe to run at any time; deploy/cron runs them
daily.
"""
import click

from ckanext.rewi_schemas.access import audit, lifecycle


@click.group(name='rewi-access', short_help='REWI access tiers and grants')
def rewi_access():
    pass


@rewi_access.command(name='expire')
def expire():
    """Expire grants and requests and send reminders."""
    result = lifecycle.expire()
    for key, value in result.items():
        click.echo('{}: {}'.format(key, value))


@rewi_access.command(name='reconcile-activity')
def reconcile_activity():
    """Restrict the activities of private datasets to their organization."""
    count = audit.reconcile_activity()
    click.echo('re-labelled activities: {}'.format(count))


def get_commands():
    return [rewi_access]
