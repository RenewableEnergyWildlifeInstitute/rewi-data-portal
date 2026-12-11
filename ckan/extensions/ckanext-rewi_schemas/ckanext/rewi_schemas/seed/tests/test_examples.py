# encoding: utf-8
"""The example datasets (seed/data/examples/) validate as the plan says.

Each one runs through the portal's own package validation (every resource
against its role's schema, then the package checks of its type), so a
change to a standard, a check or the generator that flips an outcome fails
here. The broken examples must fail for the reasons they were built to
show, not for some other one.
"""
import glob
import importlib.util
import os

import pytest

from ckanext.rewi_schemas import registry
from ckanext.rewi_schemas.packages import validation
from ckanext.rewi_schemas.seed import plan

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), *(['..'] * 6)))
GENERATOR = os.path.join(REPO, 'tests', 'fixtures', 'generate_examples.py')

#: For each broken example, text every one of which must appear somewhere
#: in its validation errors.
EXPECTED_ERRORS = {
    'demo-camtrap-invalid-values': ('133', 'mammal', 'count',
                                    '2024-05-03 06:12:00'),
    'demo-camtrap-invalid-links': ('dep-st-02', 'med-9999'),
    'demo-solar-invalid-values': ('grassland', 'mowed', '1.5', 'oktas',
                                  'flying; nectaring', 'pollinating'),
    'demo-solar-invalid-links': ('CA-B9U', 'primaryObserverID', 'CA-B4U',
                                 'Sceloporus magister'),
}


@pytest.fixture(scope='module', autouse=True)
def builtin_registry():
    registry.load_registry(extra_paths=[], include_plugins=False)
    yield
    registry.load_registry(extra_paths=[], include_plugins=False)


def _validate(dataset):
    directory = os.path.join(plan.EXAMPLES_DIR, dataset.name)
    files = [validation.ResourceFile(resource_id=role, role=role, path=path,
                                     name=role)
             for path in sorted(glob.glob(os.path.join(directory, '*.csv')))
             for role in [os.path.basename(path)[:-4]]]
    ptype = registry.REGISTRY[dataset.package_type]
    return validation.validate_files(ptype, files, checks=registry.CHECKS,
                                     name=dataset.name)


def _error_text(report):
    parts = [str(e) for e in report['errors']]
    for task in report['tasks']:
        parts.extend(str(e) for e in task['errors'])
    return '\n'.join(parts)


@pytest.mark.parametrize('dataset', plan.EXAMPLE_DATASETS,
                         ids=lambda d: d.name)
def test_example_validates_as_planned(dataset):
    report = _validate(dataset)
    if dataset.expect_valid:
        assert report['status'] == 'success', _error_text(report)[:3000]
        return
    assert report['status'] == 'failure'
    text = _error_text(report)
    missing = [m for m in EXPECTED_ERRORS[dataset.name] if m not in text]
    assert missing == [], text[:3000]


def test_every_example_directory_is_planned():
    on_disk = {name for name in os.listdir(plan.EXAMPLES_DIR)
               if os.path.isdir(os.path.join(plan.EXAMPLES_DIR, name))}
    assert on_disk == {d.name for d in plan.EXAMPLE_DATASETS}
    assert set(EXPECTED_ERRORS) == {d.name for d in plan.EXAMPLE_DATASETS
                                    if not d.expect_valid}


def test_examples_are_what_the_generator_writes():
    if not os.path.exists(GENERATOR):
        pytest.skip('tests/fixtures is not part of this tree (image)')
    spec = importlib.util.spec_from_file_location('generate_examples',
                                                  GENERATOR)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    assert generator.main(['--check', '--out', plan.EXAMPLES_DIR]) == 0, (
        'run python3 tests/fixtures/generate_examples.py')
