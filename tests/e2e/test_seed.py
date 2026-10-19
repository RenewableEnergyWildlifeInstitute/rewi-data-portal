"""The demo world ``make seed`` builds is the one the other tests assume.

Organizations and roles, the unified search over datasets, projects and
papers (R16), and the three facilities, one of them confidential: only the
two public ones are offered by the public facility autocomplete
(architecture.md 6.6). Facilities appear once the evidence worker has
promoted the facility registers, so that check waits.
"""
import pytest

from portal import ANONYMOUS, PLAN, async_timeout, wait_for

pytestmark = pytest.mark.portal


def test_organizations_and_roles(portal):
    for org in PLAN.ORGS:
        shown = portal.call(ANONYMOUS, 'organization_show',
                            {'id': org.name}, get=True)
        assert shown['title'] == org.title
    members = portal.call(PLAN.ADMIN_ALPHA, 'member_list', {
        'id': PLAN.ALPHA, 'object_type': 'user'}, get=True)
    capacity = {m[0]: m[2].lower() for m in members}
    for user in PLAN.USERS:
        role = user.role_in(PLAN.ALPHA)
        if role:
            assert capacity.get(portal.user_id(user.name)) == role, user.name
    me = portal.call(PLAN.SYSADMIN, 'user_show', {'id': PLAN.SYSADMIN},
                     get=True)
    assert me['sysadmin'] is True
    outsider_orgs = portal.call(PLAN.SYSADMIN, 'organization_list_for_user',
                                {'id': PLAN.OUTSIDER}, get=True)
    assert outsider_orgs == []


def test_unified_search_finds_every_type(portal):
    result = portal.call(ANONYMOUS, 'rewi_search', {'q': 'demo', 'rows': 5},
                         get=True)
    counts = result['type_counts']
    assert counts['projects'] >= len([p for p in PLAN.projects()
                                      if p.tier != PLAN.PRIVATE])
    assert counts['papers'] >= len(PLAN.PAPERS)
    assert counts['datasets'] >= len([d for d in PLAN.datasets()
                                      if d.tier != PLAN.PRIVATE])


def test_private_records_are_not_found_anonymously(portal):
    result = portal.call(ANONYMOUS, 'package_search', {
        'q': 'name:{}'.format(PLAN.MATRIX_DATASETS[PLAN.PRIVATE]),
        'include_private': True})
    assert result['count'] == 0


def test_three_facilities_one_confidential(portal):
    public = sorted(code for code, confidential in PLAN.FACILITIES.items()
                    if not confidential)
    hidden = [code for code, confidential in PLAN.FACILITIES.items()
              if confidential]

    def offered():
        rows = portal.call(ANONYMOUS, 'rewi_facility_autocomplete',
                           {'codes': list(PLAN.FACILITIES), 'limit': 10},
                           get=True)
        rows = rows.get('results', rows) if isinstance(rows, dict) else rows
        codes = sorted(r.get('facility_code') or r.get('code')
                       for r in rows)
        return codes if codes == public else None

    assert wait_for(offered, async_timeout(), interval=15,
                    what='facility registers promoted') == public
    for code in hidden:
        rows = portal.call(ANONYMOUS, 'rewi_facility_autocomplete',
                           {'q': code, 'limit': 10}, get=True)
        rows = rows.get('results', rows) if isinstance(rows, dict) else rows
        assert not [r for r in rows
                    if (r.get('facility_code') or r.get('code')) == code]
