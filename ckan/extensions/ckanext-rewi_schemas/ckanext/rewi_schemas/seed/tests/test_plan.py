# encoding: utf-8
"""The seed plan says what the spec asks for (no CKAN needed).

Component testing's spec: four organizations; the seven users with their
roles; two showcase projects (Public, Restricted Access) and four papers;
datasets in every tier from every shipped package type's example; one unvalidated PDF and one harvested-like
record; one active grant, one expired grant, one pending request, one
pending membership request; synthetic studies across six states and four
owners that release exactly two states under 5/3; three facilities, one
confidential.
"""
import collections
import importlib.util
import json
import os

import pytest

from ckanext.rewi_schemas.seed import files, plan

SEED_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.abspath(os.path.join(SEED_DIR, *(['..'] * 6)))
GENERATOR = os.path.join(REPO, 'tests', 'fixtures', 'generate_camtrap.py')


def test_organizations():
    assert [o.name for o in plan.ORGS] == [
        'alpha-energy', 'beta-wildlife', 'gamma-consulting', 'rewi-library']
    assert plan.ORGS[3].title == 'REWI Library'


def test_users_and_roles():
    roles = {u.name: (u.sysadmin, dict(u.memberships)) for u in plan.USERS}
    assert roles == {
        'sysadmin_rewi': (True, {}),
        'admin_alpha': (False, {'alpha-energy': 'admin'}),
        'manager_alpha': (False, {'alpha-energy': 'editor'}),
        'viewer_alpha': (False, {'alpha-energy': 'member'}),
        'admin_beta': (False, {'beta-wildlife': 'admin'}),
        'manager_beta': (False, {'beta-wildlife': 'editor'}),
        'outsider': (False, {}),
    }
    assert len({u.email for u in plan.USERS}) == len(plan.USERS)
    assert all(u.email.endswith('@example.org') for u in plan.USERS)


def test_two_projects_and_four_papers():
    # Projects are Public or Restricted Access, never Private (client
    # decision 2026-12-14).
    assert len(plan.SHOWCASE_PROJECTS) == 2
    assert {p.tier for p in plan.SHOWCASE_PROJECTS} == set(plan.PROJECT_TIERS)
    assert all(p.tier != plan.PRIVATE for p in plan.projects())
    assert len(plan.PAPERS) == 4
    assert len({p.doi for p in plan.PAPERS}) == 4
    open_access = [p for p in plan.PAPERS if p.resources]
    assert open_access and all(p.open_access for p in open_access)


def test_names_are_unique_and_links_resolve():
    names = plan.package_names()
    assert len(names) == len(set(names))
    projects = {p.name for p in plan.projects()}
    datasets = {d.name for d in plan.datasets()}
    orgs = {o.name for o in plan.ORGS}
    users = {u.name for u in plan.USERS}
    for item in plan.datasets():
        assert item.org in orgs
        if item.harvest_source or item.tier == plan.PRIVATE:
            # Private datasets cannot join research projects.
            assert item.project is None
        else:
            assert item.project in projects, item.name
    for paper in plan.PAPERS:
        assert set(paper.projects) <= projects
        assert set(paper.datasets) <= datasets
    for project in plan.projects():
        assert set(project.partner_orgs) <= orgs
        assert {u for u, _ in project.members} <= users


def test_every_tier_and_every_shipped_type():
    showcase = plan.SHOWCASE_DATASETS
    assert {d.tier for d in showcase} == set(plan.TIERS)
    assert set(plan.SHIPPED_TYPES) <= {d.package_type for d in showcase}
    camtrap_tiers = {d.tier for d in showcase
                     if d.package_type == plan.CAMTRAP and d.matrix}
    assert camtrap_tiers == set(plan.TIERS)
    for item in showcase:
        for resource in item.resources:
            if resource.source.startswith('example:'):
                assert resource.source.split(':', 1)[1].startswith(
                    item.package_type + '/')


def test_unvalidated_and_harvested():
    unvalidated = plan.dataset(plan.UNVALIDATED_DATASET)
    assert unvalidated.package_type == plan.UNVALIDATED
    assert unvalidated.resources[0].format == 'PDF'
    assert not unvalidated.harvest_source
    harvested = plan.dataset(plan.HARVESTED_DATASET)
    assert harvested.harvest_source
    assert harvested.package_type == plan.UNVALIDATED
    assert all(r.is_link for r in harvested.resources)
    assert harvested.license_id == 'notspecified'


def test_gated_tiers_have_uploads_only():
    """E13: META-ONLY and PRIVATE resources must be uploads."""
    for item in list(plan.datasets()) + list(plan.projects()):
        if item.tier != plan.PUBLIC:
            assert not any(r.is_link for r in item.resources), item.name


def test_licences_follow_the_tier_rule():
    for item in plan.datasets():
        if item.harvest_source:
            continue
        assert item.license_id == {
            plan.PUBLIC: 'cc-by-sa', plan.META_ONLY: 'rewi-restricted-grant',
            plan.PRIVATE: 'rewi-hidden'}[item.tier]


def test_contribution_rule():
    """Client decision 2026-12-14: Public data and facility registers are
    always contributed; every other dataset, Private included, only when
    the owner ticks "Contribute to the Evidence Warehouse"."""
    for item in plan.datasets() + tuple(plan.SYNTHETIC_STUDIES):
        forced = item.tier == plan.PUBLIC or getattr(
            item, 'package_type', None) == plan.FACILITY
        assert item.aggregate_ok == (forced or item.allow_aggregate_use)


def test_what_the_warehouse_loads():
    """Only contributed, valid, typed datasets are loaded (architecture.md
    6.7). The demo keeps the confidential facility register (always
    contributed) and two Restricted Access datasets contributed, and leaves
    the Restricted Access matrix dataset not contributed."""
    loaded = {d.name for d in plan.datasets() if d.loaded}
    for name in ('demo-facility-confidential', 'demo-movement',
                 'demo-solar-tortoise', 'demo-facilities',
                 plan.MATRIX_DATASETS[plan.PUBLIC]):
        assert name in loaded, name
    for name in (plan.MATRIX_DATASETS[plan.META_ONLY],
                 plan.MATRIX_DATASETS[plan.PRIVATE], plan.UNVALIDATED_DATASET,
                 plan.HARVESTED_DATASET, 'demo-camtrap-invalid-values'):
        assert name not in loaded, name
    # Every synthetic study that counts for the 5/3 rule is loaded.
    for study in plan.SYNTHETIC_STUDIES:
        assert plan.dataset(study.dataset_name).loaded == study.aggregate_ok


def test_access_state():
    meta = plan.MATRIX_DATASETS[plan.META_ONLY]
    active = [g for g in plan.GRANTS if not g.expired]
    expired = [g for g in plan.GRANTS if g.expired]
    assert [(g.user, g.package) for g in active] == [('outsider', meta)]
    assert len(expired) == 1 and expired[0].package == meta
    for grant in plan.GRANTS:
        # Decided by someone allowed to (Data Manager or Administrator of
        # the owner), for someone outside it.
        owner = plan.dataset(grant.package).org
        assert plan.user(grant.decided_by).role_in(owner) in ('admin',
                                                              'editor')
        assert plan.user(grant.user).role_in(owner) is None
    assert len(plan.ACCESS_REQUESTS) == 1
    request = plan.ACCESS_REQUESTS[0]
    assert request.user not in {g.user for g in plan.GRANTS}
    assert plan.dataset(request.package).tier == plan.META_ONLY
    assert len(plan.MEMBERSHIP_REQUESTS) == 1
    membership = plan.MEMBERSHIP_REQUESTS[0]
    assert plan.user(membership.user).role_in(membership.org) is None


def test_synthetic_studies_span_six_states_and_four_owners():
    states = {s.state for s in plan.SYNTHETIC_STUDIES}
    owners = {s.org for s in plan.SYNTHETIC_STUDIES}
    assert states == set(plan.SYNTHETIC_STATES) and len(states) == 6
    assert owners == {o.name for o in plan.ORGS}
    keys = [s.key for s in plan.SYNTHETIC_STUDIES]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize('after_load', [True, False])
def test_five_three_rule_releases_exactly_two_states(after_load):
    """Before and after the Warehouse resolves facilities (which moves
    datasets between technology cells), counting every seeded dataset."""
    released = plan.released(plan.datasets(), after_load=after_load)
    assert released == set(plan.EXPECTED_RELEASED) == {'TX', 'CA'}


def test_each_suppressed_state_fails_for_a_reason():
    counts = collections.defaultdict(lambda: [set(), set(), set()])
    for item in plan.datasets():
        if item.package_type != plan.CAMTRAP:
            continue
        for state in item.states:
            studies, owners, counting = counts[state]
            studies.add(item.study_id)
            owners.add(item.org)
            if item.aggregate_ok:
                counting.add(item.study_id)
    assert len(counts['WY'][0]) < plan.MIN_STUDIES       # studies
    assert len(counts['CO'][1]) < plan.MIN_OWNERS        # owners
    assert len(counts['AZ'][0]) >= plan.MIN_STUDIES      # opt-in only
    assert len(counts['AZ'][2]) < plan.MIN_STUDIES
    # CA is released only thanks to the META-ONLY study that opted in.
    ca = [d for d in plan.datasets() if d.states == ('CA',)
          and d.package_type == plan.CAMTRAP]
    opted = [d for d in ca if d.tier != plan.PUBLIC and d.aggregate_ok]
    assert opted
    without = [d for d in plan.datasets() if d not in opted]
    assert 'CA' not in plan.released(without)


def test_thresholds_are_what_the_layout_assumes():
    """A stricter rule releases fewer states; a looser one more."""
    assert plan.released(plan.datasets(), 6, 3) == {'TX'}
    assert {'TX', 'CA', 'WY', 'AZ'} <= plan.released(plan.datasets(), 3, 3)


def test_facilities():
    assert sum(plan.FACILITIES.values()) == 1
    confidential = [c for c, conf in plan.FACILITIES.items() if conf]
    owner = next(d for d in plan.datasets()
                 if confidential[0] in d.facilities
                 and d.package_type == plan.FACILITY)
    assert owner.tier != plan.PUBLIC  # loaded from gated data


def test_every_source_resolves():
    for item in list(plan.datasets()) + list(plan.projects()) + \
            list(plan.PAPERS):
        for resource in item.resources:
            content, filename = files.read(resource.source)
            assert filename
            if resource.is_link:
                assert content is None
            else:
                assert content, resource.source


def test_matrix_objects():
    objects = plan.matrix_objects()
    assert {(o.kind, o.tier) for o in objects} >= {
        ('dataset', t) for t in plan.TIERS} | {
        ('project', t) for t in plan.PROJECT_TIERS} | {
        ('paper', plan.PUBLIC)}
    assert ('project', plan.PRIVATE) not in {(o.kind, o.tier)
                                             for o in objects}
    for obj in objects:
        if obj.kind != 'paper':
            assert obj.org == plan.ALPHA
    users = set(plan.MATRIX_USERS) - {'anonymous'}
    assert users == {u.name for u in plan.USERS}


def test_synthetic_data_is_what_the_generator_writes():
    """seed/data/camtrap/ is generated (deterministic seeds) and committed;
    this fails when either side changed without regenerating."""
    if not os.path.exists(GENERATOR):
        pytest.skip('tests/fixtures is not part of this tree (image)')
    spec = importlib.util.spec_from_file_location('generate_camtrap',
                                                  GENERATOR)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    expected = generator.seed_files(plan)
    stale = generator.stale_files(os.path.join(files.DATA_DIR, 'camtrap'),
                                  expected)
    assert stale == [], 'run python3 tests/fixtures/generate_camtrap.py'


def test_synthetic_coordinates_stay_in_their_state():
    """The Warehouse writes back rewi_states from the deployments, so each
    study's points must lie in the state the plan gives it (checked against
    rough state bounding boxes)."""
    boxes = {'TX': (25.8, 36.5, -106.6, -93.5),
             'CA': (32.5, 42.0, -124.4, -114.1),
             'WY': (41.0, 45.0, -111.1, -104.05),
             'CO': (37.0, 41.0, -109.05, -102.05),
             'AZ': (31.3, 37.0, -114.8, -109.05),
             'NM': (31.3, 37.0, -109.05, -103.0)}
    for study in plan.SYNTHETIC_STUDIES:
        item = plan.synthetic_dataset(study)
        content, _ = files.read(item.resources[0].source)
        south, north, west, east = boxes[study.state]
        geometry = json.loads(files.bbox_geojson(content, 'latitude',
                                                 'longitude'))
        ring = geometry['coordinates'][0]
        for lon, lat in ring:
            assert south < lat < north and west < lon < east, study.key


def test_pdf_is_well_formed():
    data = files.make_pdf('Test (with parens) \\ backslash')
    assert data.startswith(b'%PDF-1.4') and data.rstrip().endswith(b'%%EOF')
    xref = int(data.rsplit(b'startxref\n', 1)[1].split(b'\n')[0])
    assert data[xref:xref + 4] == b'xref'
    offsets = [int(line[:10]) for line in
               data[xref:].split(b'\n')[3:8]]
    for number, offset in enumerate(offsets, start=1):
        assert data[offset:].startswith('{} 0 obj'.format(number).encode())
    assert files.make_pdf('x') == files.make_pdf('x')


def test_source_paths_cannot_escape():
    with pytest.raises(files.SourceError):
        files.read('data:../plan.py')
    with pytest.raises(files.SourceError):
        files.read('example:camtrap_dp_1_0_2/../package_type.yaml')
    with pytest.raises(files.SourceError):
        files.read('ftp:somewhere')
