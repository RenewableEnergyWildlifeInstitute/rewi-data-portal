# encoding: utf-8
"""PUBLIC is refused for package types with columns that must be withheld or
generalized (``rewi:sensitive`` / ``rewi:generalize``): the portal cannot yet
do either per column (architecture.md 4.4, 6)."""
import pytest

pytest.importorskip('ckan.tests.factories')

import ckan.plugins.toolkit as tk  # noqa: E402
from ckan.tests import helpers  # noqa: E402

from .conftest import ckan_markers, dataset_data, site_context  # noqa: E402

pytestmark = ckan_markers()

PLOT = 'rewi_solar_observational_1_0_0'


def _create(world, tier, package_type, **extra):
    data = dataset_data(world.org['id'], tier, rewi_package_type=package_type,
                        **extra)
    if package_type != 'unvalidated':
        data.pop('rewi_unvalidated_ack', None)
    return helpers.call_action('package_create', site_context(), **data)


def test_public_plot_survey_is_refused(world):
    with pytest.raises(tk.ValidationError) as caught:
        _create(world, 'public', PLOT)
    message = ' '.join(caught.value.error_dict['rewi_access_tier'])
    assert 'cannot be Public' in message
    assert 'site_facilities.eiaPlantCode' in message


@pytest.mark.parametrize('tier', ['meta_only', 'private'])
def test_restricted_plot_survey_is_accepted(world, tier):
    dataset = _create(world, tier, PLOT)
    assert dataset['rewi_package_type'] == PLOT
    assert dataset['rewi_access_tier'] == tier


def test_making_a_plot_survey_public_later_is_refused(world):
    dataset = _create(world, 'meta_only', PLOT)
    with pytest.raises(tk.ValidationError) as caught:
        helpers.call_action('package_patch', site_context(), id=dataset['id'],
                            rewi_access_tier='public')
    assert 'rewi_access_tier' in caught.value.error_dict


@pytest.mark.parametrize('package_type', ['camtrap_dp_1_0_2', 'unvalidated'])
def test_other_types_can_still_be_public(world, package_type):
    dataset = _create(world, 'public', package_type)
    assert dataset['rewi_access_tier'] == 'public'
