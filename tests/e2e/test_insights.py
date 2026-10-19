"""The 5/3 disclosure rule on the logged-in dashboards (R25; architecture.md
10.2, risk 4).

The seed lays out 28 synthetic camera-trap studies in six states so that
exactly two states (``plan.EXPECTED_RELEASED``) reach 5 studies from 3
owners. Each suppressed state fails for a different reason: too few
studies (WY), too few owners (CO), owners that did not opt in to aggregate
use (AZ), both (NM).

Checked here, through the public API:

- the released states are exactly the expected ones and the suppressed
  states have no row at all (absent, not zero), drawn as "Fewer than 5
  studies from 3 owners";
- national and state totals add up the released rows only (secondary
  suppression: nothing recoverable by subtraction);
- the public statistics (R24) answer anonymously and the registered view
  does not.

The marts refresh after every promotion and at the end of ``make seed``;
the test waits up to REWI_E2E_ASYNC_TIMEOUT for them to show the seed.
"""
import pytest

from portal import ANONYMOUS, PLAN, async_timeout, wait_for

pytestmark = pytest.mark.portal

VIEWER = PLAN.VIEWER_ALPHA


def _summary(portal):
    return portal.call(VIEWER, 'rewi_stats_registered', {
        'view': 'state_summary', 'geometry': False}, get=True)


@pytest.fixture(scope='module')
def summary(portal):
    def ready():
        result = _summary(portal)
        if not result.get('available'):
            return None
        states = {row['stusps'] for row in result['states']}
        return result if PLAN.EXPECTED_RELEASED <= states else None
    return wait_for(ready, async_timeout(), interval=15,
                    what='marts showing the seeded studies')


def test_released_states_are_exactly_the_expected(summary):
    released = {row['stusps'] for row in summary['states']}
    assert released == set(PLAN.EXPECTED_RELEASED), released
    for row in summary['states']:
        assert row['n_studies'] >= summary['thresholds']['min_studies']
        assert row['n_owners'] >= summary['thresholds']['min_owners']


def test_suppressed_states_are_absent(summary):
    rows = summary['states'] + summary['details']
    present = {row.get('stusps') for row in rows}
    assert not present & set(PLAN.EXPECTED_SUPPRESSED), present
    by_state = {f['properties'].get('stusps'): f['properties']
                for f in summary['map']['features']}
    label = summary['thresholds']['label']
    assert label == 'Fewer than {} studies from {} owners'.format(
        PLAN.MIN_STUDIES, PLAN.MIN_OWNERS)
    for state in PLAN.EXPECTED_SUPPRESSED:
        props = by_state[state]
        assert props['released'] is False, (state, props)
        assert props.get('label') == label
        # No numbers at all for a suppressed state.
        assert not props.get('n_studies') and not props.get('camera_days')
    for state in PLAN.EXPECTED_RELEASED:
        assert by_state[state]['released'] is True


def test_totals_add_up_released_rows_only(summary):
    national = summary['national']
    states = summary['states']
    assert national is not None
    for measure in ('n_deployments', 'camera_days'):
        assert float(national[measure]) == pytest.approx(
            sum(float(row[measure]) for row in states)), measure
    for row in states:
        details = [d for d in summary['details']
                   if d['state_fips'] == row['state_fips']]
        assert details, row
        for measure in ('n_deployments', 'camera_days'):
            assert float(row[measure]) == pytest.approx(
                sum(float(d[measure]) for d in details)), (row, measure)
        # Distinct counts: the state total can't exceed its cells' sum.
        assert row['n_studies'] <= sum(d['n_studies'] for d in details)
    assert national['n_studies'] <= sum(r['n_studies'] for r in states)
    assert national['n_studies'] >= max(r['n_studies'] for r in states)
    # Only released cells: every detail row passes the rule itself.
    for detail in summary['details']:
        assert detail['n_studies'] >= PLAN.MIN_STUDIES
        assert detail['n_owners'] >= PLAN.MIN_OWNERS


def test_registered_view_needs_login(portal):
    response = portal.action(ANONYMOUS, 'rewi_stats_registered',
                             {'view': 'state_summary'}, get=True)
    assert response.status_code == 403
    page = portal.get(ANONYMOUS, '/insights/explore')
    assert page.status_code in (302, 303)
    assert '/user/login' in page.headers.get('Location', '')


def test_public_statistics_are_anonymous(portal, summary):
    stats = portal.call(ANONYMOUS, 'rewi_stats_public', get=True)
    assert stats['available'] is True
    assert stats['datasets'] >= len(PLAN.datasets()) - sum(
        1 for d in PLAN.datasets() if d.tier == PLAN.PRIVATE)
    for path in ('/insights', '/insights/coverage'):
        assert portal.get(ANONYMOUS, path).status_code == 200, path


def test_species_rows_are_released_only(portal):
    result = portal.call(VIEWER, 'rewi_stats_registered', {
        'view': 'species_by_region', 'region_type': 'state'}, get=True)
    for row in result.get('rows') or []:
        assert row.get('n_studies', PLAN.MIN_STUDIES) >= PLAN.MIN_STUDIES
        assert row.get('n_owners', PLAN.MIN_OWNERS) >= PLAN.MIN_OWNERS
