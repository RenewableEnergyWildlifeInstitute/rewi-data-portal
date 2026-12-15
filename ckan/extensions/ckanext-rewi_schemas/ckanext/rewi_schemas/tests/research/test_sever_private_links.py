# encoding: utf-8
"""``ckan rewi-research sever-private-links`` (research/sever.py): the
upgrade step for "Private datasets cannot join projects or papers; projects
are never Private" (architecture.md 7.2). Runs with rewi_access and the real
schemas, which is how the portal runs, so the audit rows are real."""
import pytest

pytest.importorskip('ckan.tests.factories')
pytest.importorskip('ckanext.rewi_schemas.access.plugin')

import ckan.model as model  # noqa: E402
from ckan.tests import factories, helpers  # noqa: E402

from .test_with_access import (  # noqa: E402,F401
    access_research_db,
    pytestmark,
)


def _internal():
    site = helpers.call_action('get_site_user', {'ignore_auth': True})
    return {'user': site['name'], 'ignore_auth': True,
            'rewi_internal': True}


def _force_private(pkg_id):
    """What an upgraded portal still holds: a Private project (or any
    record) saved before the rule existed."""
    pkg = model.Package.get(pkg_id)
    pkg.extras['rewi_access_tier'] = 'private'
    pkg.private = True
    model.Session.commit()


@pytest.fixture
def legacy(world):
    """Links and tiers from before the upgrade, written behind the
    validators' back (the pipeline's rewi_internal, or the database)."""
    admin = factories.User()
    helpers.call_action('member_create', {'ignore_auth': True},
                        id=world.alpha['id'], object=admin['name'],
                        object_type='user', capacity='admin')
    private = helpers.call_action(
        'package_create', _internal(), name='legacy-private',
        title='Legacy private counts', owner_org=world.alpha['id'],
        rewi_package_type='unvalidated', rewi_unvalidated_ack='true',
        rewi_location_precision='county', rewi_access_tier='meta_only',
        research_project=world.project['id'])
    public = world.make_dataset(world.alpha_editor, world.alpha,
                                rewi_access_tier='public')
    paper = world.make_paper(world.alpha_editor, world.alpha,
                             title='Legacy paper',
                             related_datasets=[private['id'], public['id']])
    _force_private(private['id'])
    project = world.make_project(world.alpha_editor, world.alpha,
                                 title='Legacy private project')
    _force_private(project['id'])
    secret = factories.Organization(name='secret-lab')
    hidden_project = world.make_project(world.sysadmin, secret,
                                        title='Secret project')
    _force_private(hidden_project['id'])
    org = model.Group.get(secret['id'])
    org.extras['rewi_hidden'] = 'true'
    model.Session.commit()
    return {'admin': admin, 'private': private, 'public': public,
            'paper': paper, 'project': project,
            'hidden_project': hidden_project}


@pytest.fixture
def mails(monkeypatch):
    from ckanext.rewi_schemas.access import mail
    sent = []

    def fake(users, subject, template, extra_vars):
        users = list(users)
        sent.append({'to': sorted(u.name for u in users),
                     'org': extra_vars['org'].name,
                     'lines': extra_vars['lines'],
                     'body': mail._render(template, dict(
                         extra_vars, recipient=users[0]))})
        return len([u for u in users if u.email])
    monkeypatch.setattr(mail, 'send_many', fake)
    return sent


def _audit(action):
    from ckanext.rewi_schemas.access.model import Audit
    return model.Session.query(Audit).filter_by(action=action).all()


def test_dry_run_changes_nothing(world, legacy, mails):
    from ckanext.rewi_schemas.research import sever
    report = sever.run(dry_run=True)
    assert [c.pkg.id for c in report.datasets] == [legacy['private']['id']]
    assert [c.pkg.id for c in report.papers] == [legacy['paper']['id']]
    assert report.papers[0].removed == [legacy['private']['id']]
    assert [c.pkg.id for c in report.projects] == [legacy['project']['id']]
    assert [c.pkg.id for c in report.hidden_projects] == [
        legacy['hidden_project']['id']]
    assert mails == []
    assert model.Package.get(legacy['private']['id']).extras[
        'research_project'] == world.project['id']
    lines = sever.summary(report, dry_run=True)
    assert lines[-1].startswith('Dry run, nothing changed. Datasets '
                                'unlinked from projects: 1. Papers changed: '
                                '1 (1 links). Projects made Public: 1. '
                                'Projects led by hidden organizations, left '
                                'for a sysadmin: 1.')


def test_run_severs_converts_audits_mails_and_is_idempotent(
        world, legacy, mails):
    from ckanext.rewi_schemas.research import sever
    report = sever.run()
    assert not report.failures

    dataset = model.Package.get(legacy['private']['id'])
    assert not dataset.extras.get('research_project')
    assert dataset.extras['rewi_access_tier'] == 'private'
    shown = helpers.call_action('package_show', {'ignore_auth': True},
                                id=legacy['paper']['id'])
    assert shown['related_datasets'] == [legacy['public']['id']]
    project = model.Package.get(legacy['project']['id'])
    assert project.extras['rewi_access_tier'] == 'public'
    assert project.private is False
    hidden = model.Package.get(legacy['hidden_project']['id'])
    assert hidden.extras['rewi_access_tier'] == 'private'

    severed = _audit(sever.DATASET_SEVERED)
    assert [(r.object_id, r.detail['project_id']) for r in severed] == [
        (dataset.id, world.project['id'])]
    assert [(r.object_id, r.detail['removed_dataset_ids'])
            for r in _audit(sever.PAPER_SEVERED)] == [
        (legacy['paper']['id'], [dataset.id])]
    assert [r.object_id for r in _audit(sever.PROJECT_PUBLIC)] == [
        project.id]

    # One mail, to alpha's Administrators, listing all three changes.
    assert [m['org'] for m in mails] == [world.alpha['name']]
    assert legacy['admin']['name'] in mails[0]['to']
    assert len(mails[0]['lines']) == 3
    assert 'Legacy private counts' in mails[0]['body']
    assert 'Legacy private project' in mails[0]['body']
    assert report.mails == 1

    again = sever.run()
    assert not again.changes
    assert [c.pkg.id for c in again.hidden_projects] == [hidden.id]
    assert len(mails) == 1
    assert len(_audit(sever.DATASET_SEVERED)) == 1


def test_cli(world, legacy, mails, cli):
    from ckanext.rewi_schemas.research.cli import rewi_research
    result = cli.invoke(rewi_research, ['sever-private-links', '--dry-run'])
    assert result.exit_code == 0, result.output
    assert 'Dry run, nothing changed.' in result.output
    assert 'led by hidden organization secret-lab' in result.output
    result = cli.invoke(rewi_research, ['sever-private-links'])
    assert result.exit_code == 0, result.output
    assert 'Projects made Public: 1.' in result.output
    assert 'Mails sent: 1.' in result.output
