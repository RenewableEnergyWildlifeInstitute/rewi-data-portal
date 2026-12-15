#!/usr/bin/env python3
"""The expected access matrix, generated from the rule (architecture.md 6.4).

The release gate (architecture.md 15, risk 2) is a table: every demo user x
every tier x every channel that hands out file contents or locations.
Writing that table by hand would let a typo hide a leak, so it is computed
here from the rule and committed as ``expected_matrix.yaml``:

- E1 visibility: PUBLIC and META-ONLY metadata is anonymous (R2); PRIVATE
  is visible to the owning organization and sysadmins only (R21).
- E3 download: never anonymous (R2, sent to the login page); sysadmin and
  org members in any role yes (R22); Private no one else; Public any
  logged-in user (R20) unless under embargo (6.7); Restricted Access, and
  Public under embargo, with an active grant (R21; an expired grant does
  not count) or as a listed member of the dataset's research project
  (7.3).
- E4/E5: whoever may not download sees the gated ``/download`` URL instead
  of the stored one, in package_show, resource_show and search alike; no
  one gets ``res_url`` from search fields or facets.
- E6/E7: datastore reads, the dump view and validation reports follow E3;
  ``_table_metadata`` is sysadmin-only.
- E15: DCAT never emits Private datasets (for anyone); Restricted Access
  distributions, and Public ones under embargo, have no
  ``dcat:downloadURL``.

Users and objects come from the seed plan (``seed/plan.py``), so the seed,
this table and the tests share one source.

    python3 tests/e2e/matrix_rule.py           # rewrite expected_matrix.yaml
    python3 tests/e2e/matrix_rule.py --check   # exit 1 if it is stale
"""
import argparse
import os
import sys
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from portal import ANONYMOUS, PLAN  # noqa: E402

EXPECTED_PATH = os.path.join(HERE, 'expected_matrix.yaml')

#: Channels per object kind, and what each outcome means to the test.
CHANNELS = {
    'download': 'GET /<type>/<name>/resource/<id>/download: allow = 200 '
                'with the file; login = 302 to /user/login?came_from=; '
                'deny = 403',
    'download_named': 'GET /<type>/<id>/resource/<id>/download/<file>: as '
                      'download',
    'resource_show': 'resource_show: url = the stored URL; redacted = the '
                     'gated /download URL; not_found = 404 (a private '
                     'dataset is indistinguishable from a missing one, '
                     'E1/R21)',
    'package_show': 'package_show: as resource_show, for the first '
                    'resource',
    'search': 'package_search include_private: url / redacted as above; '
              'absent = not in the results',
    'datastore_search': 'datastore_search: allow = 200; deny = 403',
    'datastore_dump': 'GET /datastore/dump/<id>: allow = 200; deny = '
                      '403/404, no rows',
    'validation_report': 'resource_validation_show: allow = 200 (or 404 '
                         'when no report exists); deny = 403',
    'dcat_dataset': 'GET /dataset/<name>.ttl: public = 200; '
                    'no_download_url = 200 without dcat:downloadURL; '
                    'absent = 403/404',
    'dcat_catalog': 'GET /catalog.ttl: listed / absent',
}
KIND_CHANNELS = {
    'dataset': ('download', 'download_named', 'resource_show',
                'package_show', 'search', 'datastore_search',
                'datastore_dump', 'validation_report', 'dcat_dataset',
                'dcat_catalog'),
    'project': ('download', 'download_named', 'resource_show',
                'package_show', 'search'),
    'paper': ('download', 'download_named', 'resource_show', 'package_show',
              'search'),
}
USER_CHANNELS = {
    'table_metadata': 'datastore_search resource_id=_table_metadata: '
                      'allow = 200 (sysadmin only); deny = 403',
    'search_res_url': 'package_search fl=res_url & facet.field=res_url: '
                      'never returned (E5)',
}


def relation(user: str, obj) -> str:
    """How ``user`` stands to ``obj``: anonymous, sysadmin, member,
    grantee, expired_grantee or non_member."""
    if user == ANONYMOUS:
        return 'anonymous'
    person = PLAN.user(user)
    if person.sysadmin:
        return 'sysadmin'
    if person.role_in(obj.org):
        return 'member'
    if user in obj.grants:
        return 'grantee'
    if user in getattr(obj, 'project_members', ()):
        return 'project_member'
    if user in obj.expired_grants:
        return 'expired_grantee'
    return 'non_member'


def visible(user: str, obj) -> bool:
    """E1."""
    return obj.tier != PLAN.PRIVATE or relation(user, obj) in (
        'sysadmin', 'member')


def download(user: str, obj) -> str:
    """E3: allow, login or deny."""
    rel = relation(user, obj)
    if rel == 'anonymous':
        return 'login'
    if rel in ('sysadmin', 'member'):
        return 'allow'
    if obj.tier == PLAN.PRIVATE:
        return 'deny'
    embargoed = getattr(obj, 'embargoed', False)
    if obj.tier == PLAN.PUBLIC and not embargoed:
        return 'allow'
    if rel in ('grantee', 'project_member'):
        return 'allow'
    return 'deny'


def expected(user: str, obj) -> Dict[str, str]:
    allowed = download(user, obj) == 'allow'
    seen = visible(user, obj)
    url = 'url' if allowed else 'redacted'
    outcomes = {
        'download': download(user, obj),
        'download_named': download(user, obj),
        'resource_show': url if seen else 'not_found',
        'package_show': url if seen else 'not_found',
        'search': url if seen else 'absent',
        'datastore_search': 'allow' if allowed else 'deny',
        'datastore_dump': 'allow' if allowed else 'deny',
        'validation_report': 'allow' if allowed else 'deny',
        'dcat_dataset': 'no_download_url' if (
            obj.tier == PLAN.PUBLIC and getattr(obj, 'embargoed', False))
        else {PLAN.PUBLIC: 'public',
              PLAN.META_ONLY: 'no_download_url',
              PLAN.PRIVATE: 'absent'}[obj.tier],
        'dcat_catalog': 'absent' if obj.tier == PLAN.PRIVATE else 'listed',
    }
    return {channel: outcomes[channel]
            for channel in KIND_CHANNELS[obj.kind]}


def build() -> Dict[str, Any]:
    objects = PLAN.matrix_objects()
    users: Dict[str, Any] = {}
    for user in PLAN.MATRIX_USERS:
        users[user] = {
            'table_metadata': 'allow' if user != ANONYMOUS
            and PLAN.user(user).sysadmin else 'deny',
            'search_res_url': 'never',
        }
    return {
        'rule': 'architecture.md 6.4 E1-E7, E15 (generated by '
                'tests/e2e/matrix_rule.py; do not edit)',
        'channels': dict(CHANNELS, **USER_CHANNELS),
        'users': users,
        'objects': {o.name: {'kind': o.kind, 'tier': o.tier, 'org': o.org,
                             'resource': o.resource,
                             'grants': list(o.grants),
                             'expired_grants': list(o.expired_grants),
                             'project_members': list(o.project_members),
                             'embargoed': o.embargoed}
                    for o in objects},
        'expected': {o.name: {user: expected(user, o)
                              for user in PLAN.MATRIX_USERS}
                     for o in objects},
    }


def render(doc: Dict[str, Any]) -> str:
    import yaml
    header = ('# Expected access matrix (architecture.md 15, risk 2).\n'
              '# GENERATED by tests/e2e/matrix_rule.py from the rule in '
              'architecture.md 6.4\n# and the seed plan; do not edit by '
              'hand. Regenerate: python3 tests/e2e/matrix_rule.py\n')
    return header + yaml.safe_dump(doc, sort_keys=False, width=79,
                                   default_flow_style=False)


def load_expected(path: str = EXPECTED_PATH) -> Dict[str, Any]:
    import yaml
    with open(path, encoding='utf-8') as handle:
        return yaml.safe_load(handle)


def stale(path: str = EXPECTED_PATH) -> List[str]:
    """Differences between the committed table and the rule."""
    try:
        committed = load_expected(path)
    except FileNotFoundError:
        return ['{} is missing'.format(path)]
    fresh = build()
    problems = []
    for key in fresh:
        if committed.get(key) != fresh[key]:
            problems.append('section {!r} differs'.format(key))
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Generate the expected '
                                                 'access matrix.')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    if args.check:
        problems = stale()
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0
    with open(EXPECTED_PATH, 'w', encoding='utf-8') as handle:
        handle.write(render(build()))
    print('wrote {}'.format(EXPECTED_PATH))
    return 0


if __name__ == '__main__':
    sys.exit(main())
