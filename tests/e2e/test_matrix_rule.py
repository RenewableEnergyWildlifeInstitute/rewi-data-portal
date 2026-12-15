"""The committed expected matrix is the rule's output, and the rule says
what architecture.md 6.4 says. Runs without a portal."""
import matrix_rule
from portal import ANONYMOUS, PLAN


def test_expected_matrix_is_current():
    assert matrix_rule.stale() == [], (
        'expected_matrix.yaml is stale: run python3 tests/e2e/'
        'matrix_rule.py')


def _obj(tier, kind='dataset'):
    return next(o for o in PLAN.matrix_objects()
                if o.tier == tier and o.kind == kind)


def test_rule_spot_checks():
    public, meta, private = (_obj(t) for t in PLAN.TIERS)
    # R2: never anonymous, but metadata is discoverable.
    assert matrix_rule.download(ANONYMOUS, public) == 'login'
    assert matrix_rule.visible(ANONYMOUS, meta)
    assert not matrix_rule.visible(ANONYMOUS, private)
    # R20: a non-member downloads PUBLIC only.
    assert matrix_rule.download(PLAN.ADMIN_BETA, public) == 'allow'
    assert matrix_rule.download(PLAN.ADMIN_BETA, meta) == 'deny'
    # R21: the grant is the one exception; expiry ends it.
    assert matrix_rule.download(PLAN.OUTSIDER, meta) == 'allow'
    assert matrix_rule.download(PLAN.MANAGER_BETA, meta) == 'deny'
    assert matrix_rule.download(PLAN.OUTSIDER, private) == 'deny'
    # R22: a Viewer reads everything of its own organization.
    assert matrix_rule.download(PLAN.VIEWER_ALPHA, private) == 'allow'
    # E15: PRIVATE never in DCAT, even for the sysadmin.
    assert matrix_rule.expected(PLAN.SYSADMIN, private)['dcat_dataset'] == \
        'absent'
    # A grant on the dataset does not open the META-ONLY project.
    meta_project = _obj(PLAN.META_ONLY, 'project')
    assert matrix_rule.download(PLAN.OUTSIDER, meta_project) == 'deny'


def test_every_matrix_relation_is_covered():
    relations = {matrix_rule.relation(user, obj)
                 for obj in PLAN.matrix_objects()
                 for user in PLAN.MATRIX_USERS}
    assert relations == {'anonymous', 'sysadmin', 'member', 'grantee',
                         'expired_grantee', 'non_member'}
    roles = {PLAN.user(u).role_in(PLAN.ALPHA) for u in PLAN.MATRIX_USERS
             if u != ANONYMOUS}
    assert {'admin', 'editor', 'member'} <= roles


def test_every_tier_and_kind_is_in_the_matrix():
    seen = {(o.kind, o.tier) for o in PLAN.matrix_objects()}
    for tier in PLAN.TIERS:
        assert ('dataset', tier) in seen
    # Projects are Public or Restricted Access, never Private (client
    # decision 2026-12-14).
    for tier in PLAN.PROJECT_TIERS:
        assert ('project', tier) in seen
    assert ('project', PLAN.PRIVATE) not in seen
    assert ('paper', PLAN.PUBLIC) in seen


def test_embargo_and_project_members():
    """architecture.md 6.7, 7.3 (client decision 2026-12-14). No seeded
    dataset is embargoed and the seeded project members of the matrix
    datasets are alpha members already, so the rule is checked here on
    variations of the seeded objects."""
    import dataclasses
    public, meta, private = (_obj(t) for t in PLAN.TIERS)
    embargoed = dataclasses.replace(public, embargoed=True)
    assert matrix_rule.download(PLAN.ADMIN_BETA, embargoed) == 'deny'
    assert matrix_rule.download(PLAN.VIEWER_ALPHA, embargoed) == 'allow'
    assert matrix_rule.expected(PLAN.ADMIN_BETA, embargoed)[
        'dcat_dataset'] == 'no_download_url'
    assert matrix_rule.visible(ANONYMOUS, embargoed)
    for obj in (meta, embargoed, private):
        listed = dataclasses.replace(obj, project_members=(PLAN.ADMIN_BETA,))
        assert matrix_rule.download(PLAN.ADMIN_BETA, listed) == (
            'deny' if obj is private else 'allow')
        assert matrix_rule.download(PLAN.MANAGER_BETA, listed) == 'deny'
