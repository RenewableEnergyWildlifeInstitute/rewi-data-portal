# encoding: utf-8
"""The forward_auth decision matrix as pure functions (no CKAN stack).

test_views.py repeats the matrix through the real endpoint with real users;
this file pins the rule itself and runs anywhere.
"""
import pytest

from ckanext.rewi_schemas.apps import auth


def _requester(kind):
    if kind == 'anonymous':
        return auth.ANONYMOUS
    member = kind == 'org_member'

    def is_org_member():
        return member

    return auth.Requester(
        authenticated=True,
        user_id='id-' + kind,
        user_name='name-' + kind,
        sysadmin=kind == 'sysadmin',
        is_org_member=is_org_member,
    )


#: (user kind, audience) -> expected status. The R29/E16 contract.
MATRIX = {
    ('anonymous', 'public'): 200,
    ('anonymous', 'logged_in'): 401,
    ('anonymous', 'org_member'): 401,
    ('logged_in', 'public'): 200,
    ('logged_in', 'logged_in'): 200,
    ('logged_in', 'org_member'): 403,
    ('org_member', 'public'): 200,
    ('org_member', 'logged_in'): 200,
    ('org_member', 'org_member'): 200,
    ('sysadmin', 'public'): 200,
    ('sysadmin', 'logged_in'): 200,
    ('sysadmin', 'org_member'): 200,
}


@pytest.mark.parametrize('kind,audience', sorted(MATRIX))
def test_matrix(kind, audience):
    decision = auth.decide({'slug': 'x', 'audience': audience},
                           _requester(kind))
    assert decision.status == MATRIX[(kind, audience)]
    if decision.status == 200:
        assert set(decision.headers) == set(auth.IDENTITY_HEADERS)
    else:
        assert decision.headers == {}


@pytest.mark.parametrize('kind', ['anonymous', 'logged_in', 'sysadmin'])
def test_unknown_app_is_404_for_everyone(kind):
    assert auth.decide(None, _requester(kind)).status == 404


def test_identity_headers_for_logged_in_user():
    decision = auth.decide({'audience': 'logged_in'}, _requester('logged_in'))
    assert decision.headers == {
        'X-Rewi-User-Id': 'id-logged_in',
        'X-Rewi-User-Name': 'name-logged_in',
        'X-Rewi-Sysadmin': 'false',
    }


def test_sysadmin_header_true():
    decision = auth.decide({'audience': 'public'}, _requester('sysadmin'))
    assert decision.headers['X-Rewi-Sysadmin'] == 'true'


def test_anonymous_on_public_app_gets_empty_identity():
    decision = auth.decide({'audience': 'public'}, auth.ANONYMOUS)
    assert decision.headers == {
        'X-Rewi-User-Id': '', 'X-Rewi-User-Name': '',
        'X-Rewi-Sysadmin': 'false'}


def test_unknown_audience_fails_closed():
    assert auth.decide({'audience': 'everyone'},
                       _requester('logged_in')).status == 403
    assert auth.decide({'audience': None}, auth.ANONYMOUS).status == 401


def test_membership_lookup_only_for_org_member_apps():
    calls = []
    requester = auth.Requester(True, 'u', 'n', False,
                               lambda: calls.append(1) or True)
    auth.decide({'audience': 'logged_in'}, requester)
    auth.decide({'audience': 'public'}, requester)
    assert calls == []
    auth.decide({'audience': 'org_member'}, requester)
    assert calls == [1]


def test_sysadmin_skips_membership_lookup():
    def boom():
        raise AssertionError('should not be called')
    requester = auth.Requester(True, 'u', 'n', True, boom)
    assert auth.decide({'audience': 'org_member'}, requester).status == 200
