# encoding: utf-8
"""Pure functions of rewi_access: grant expiry parsing and capping (R21),
the download-statistics window (R23), the governance timeline merge (R12),
the search whitelist (E5), role and tier labels (R21, R22) and the
activity snapshot stub. They import CKAN but need no database."""
import datetime

import pytest

pytest.importorskip('ckan')

import ckan.plugins.toolkit as tk  # noqa: E402

from ckanext.rewi_schemas.access import actions  # noqa: E402
from ckanext.rewi_schemas.access import activity  # noqa: E402
from ckanext.rewi_schemas.access import governance  # noqa: E402
from ckanext.rewi_schemas.access import helpers  # noqa: E402
from ckanext.rewi_schemas.access import policy  # noqa: E402
from ckanext.rewi_schemas.access import redaction  # noqa: E402

UTC = datetime.timezone.utc
AT = datetime.datetime(2026, 10, 15, 12, 0, tzinfo=UTC)


class TestParseExpiry(object):

    def test_date_means_end_of_that_day(self):
        assert actions.parse_expiry('2026-11-01', AT) == datetime.datetime(
            2026, 11, 1, 23, 59, 59, tzinfo=UTC)

    def test_naive_datetime_is_utc(self):
        assert actions.parse_expiry('2026-11-01T08:30:00', AT) == \
            datetime.datetime(2026, 11, 1, 8, 30, tzinfo=UTC)
        assert actions.parse_expiry('2026-11-01T08:30:00Z', AT).tzinfo

    def test_past_and_garbage_refused(self):
        for value in ('2026-10-14', '2026-10-15T11:00:00', 'soon', '31/12'):
            with pytest.raises(tk.ValidationError) as err:
                actions.parse_expiry(value, AT)
            assert 'expires_at' in err.value.error_dict

    def test_capped_at_max_grant_days(self):
        last_day = (AT + datetime.timedelta(days=365)).date().isoformat()
        assert actions.parse_expiry(last_day, AT)
        day_after = (AT + datetime.timedelta(days=366)).date().isoformat()
        with pytest.raises(tk.ValidationError):
            actions.parse_expiry(day_after, AT)
        exact_cap = AT + datetime.timedelta(days=365)
        assert actions.parse_expiry(exact_cap.isoformat(), AT) == exact_cap
        with pytest.raises(tk.ValidationError):
            actions.parse_expiry(
                (exact_cap + datetime.timedelta(hours=1)).isoformat(), AT)

    def test_default_expiry(self):
        class Req(object):
            requested_days = None
        assert actions.default_expiry(Req(), AT) == \
            AT + datetime.timedelta(days=90)
        Req.requested_days = 1000
        assert actions.default_expiry(Req(), AT) == \
            AT + datetime.timedelta(days=365)


@pytest.mark.parametrize('months,expected', [
    (1, datetime.datetime(2026, 10, 1, tzinfo=UTC)),
    (12, datetime.datetime(2025, 11, 1, tzinfo=UTC)),
    (10, datetime.datetime(2026, 1, 1, tzinfo=UTC)),
    (11, datetime.datetime(2025, 12, 1, tzinfo=UTC)),
])
def test_months_ago(months, expected):
    assert actions.months_ago(AT, months) == expected


class TestGovernanceMerge(object):

    def test_newest_first_and_untimed_last(self):
        a = governance.entry('activity', '2026-10-01T10:00:00', 'A')
        b = governance.entry('audit', AT, 'B')
        c = governance.entry('validation', None, 'C')
        d = governance.entry('package_validation',
                             datetime.datetime(2026, 10, 5), 'D')
        merged = governance.merge([[a, c], [b], [d]], limit=10)
        assert [e['title'] for e in merged] == ['B', 'D', 'A', 'C']
        assert merged[0]['ts'] == AT.isoformat()
        assert merged[-1]['ts'] is None

    def test_limit(self):
        entries = [governance.entry('audit', AT - datetime.timedelta(
            days=i), str(i)) for i in range(5)]
        assert [e['title'] for e in governance.merge([entries], 2)] == \
            ['0', '1']

    def test_as_utc(self):
        assert governance.as_utc('2026-10-15T12:00:00Z') == AT
        assert governance.as_utc(datetime.datetime(2026, 10, 15, 12)) == AT
        assert governance.as_utc('nonsense') is None
        assert governance.as_utc(None) is None


class TestSearchWhitelist(object):

    def test_fl_and_facets(self):
        data = redaction.whitelist_search_params({
            'fl': 'id,name,res_url validated_data_dict',
            'facet.field': '["organization", "res_url", "rewi_access_tier"]',
        })
        assert data['fl'] == ['id', 'name']
        assert data['facet.field'] == ['organization', 'rewi_access_tier']

    def test_fl_losing_everything_falls_back_to_id(self):
        assert redaction.whitelist_search_params(
            {'fl': ['res_url', 'data_dict']})['fl'] == ['id']

    def test_untouched_when_absent(self):
        assert redaction.whitelist_search_params({'q': 'x'}) == {'q': 'x'}

    def test_whitelist_contains_the_architecture_index_keys(self):
        for key in ('rewi_access_tier', 'rewi_package_type',
                    'rewi_package_validation_status', 'research_project',
                    'research_projects', 'rewi_taxa', 'rewi_states', 'year',
                    'paper_doi', 'vocab_rewi_taxa', 'vocab_rewi_states'):
            assert key in redaction.allowed_facets()
            assert key in redaction.allowed_fl()
        for key in ('res_url', 'urls', 'data_dict', 'validated_data_dict',
                    'rewi_spatial_exact', 'extras_rewi_spatial_exact'):
            assert key not in redaction.allowed_fl()
            assert key not in redaction.allowed_facets()


class TestLabels(object):

    @pytest.mark.parametrize('role,label', [
        ('admin', 'Administrator'), ('editor', 'Data Manager'),
        ('member', 'Viewer'), ('Admin', 'Administrator'),
        ('Editor', 'Data Manager'), ('Member', 'Viewer'), ('', ''),
        ('custom', 'custom')])
    def test_role_label(self, role, label):
        assert helpers.rewi_role_label(role) == label

    def test_role_options(self):
        options = helpers.rewi_role_options([{'value': 'admin'},
                                             {'value': 'member'}])
        assert options == [{'value': 'admin', 'text': 'Administrator'},
                           {'value': 'member', 'text': 'Viewer'}]

    def test_tier_info(self):
        assert helpers.rewi_tier_info('public')['label'] == 'Public'
        assert 'CC BY-SA 4.0' in helpers.rewi_tier_info('public')['summary']
        assert helpers.rewi_tier_info('bogus')['tier'] == 'meta_only'


class TestTierOfDict(object):

    def test_field_extras_and_fallbacks(self):
        assert policy.tier_of_dict({'rewi_access_tier': 'public'}) == \
            'public'
        assert policy.tier_of_dict({'extras': [
            {'key': 'rewi_access_tier', 'value': 'private'}]}) == 'private'
        assert policy.tier_of_dict({'private': True}) == 'private'
        assert policy.tier_of_dict({}) == 'meta_only'
        assert policy.tier_of_dict({'rewi_access_tier': 'nonsense',
                                    'private': False}) == 'meta_only'


def test_activity_stub_keeps_only_the_title_fields():
    snapshot = {'id': 'p1', 'name': 'n', 'title': 'T', 'type': 'dataset',
                'owner_org': 'o', 'private': False, 'state': 'active',
                'rewi_spatial_exact': '{"type": "Point"}',
                'resources': [{'url': 'https://secret.example.org/x.csv'}],
                'notes': 'long text'}
    stub = activity.stub(snapshot)
    assert set(stub) == set(activity.STUB_KEYS)
    assert 'secret' not in str(stub)
