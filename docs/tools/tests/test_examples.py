"""The package-type tutorial's example is a real, loadable type.

docs/developer/package-types.md walks through bat_acoustic_v1 and tells
readers to copy docs/developer/examples/bat_acoustic_v1/. These tests load
it with the portal's own registry (which needs no CKAN) as a drop-in type,
and validate its example package with frictionless when it is installed
(it is in the CKAN image; CI's docs job may skip that part).
"""
import importlib.util
import os

import hooks
import pytest

EXAMPLE = os.path.join(hooks.REPO_ROOT, 'docs', 'developer', 'examples',
                       'bat_acoustic_v1')


def load_registry_module():
    """Import ext/registry.py by path, so the ckanext namespace (and CKAN)
    is never imported."""
    path = os.path.join(hooks.REPO_ROOT, hooks.EXTENSION_PKG, 'registry.py')
    spec = importlib.util.spec_from_file_location('rewi_registry_for_docs',
                                                  path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tutorial_type_loads_as_a_drop_in():
    registry = load_registry_module()
    ptype = registry.load_package_type(EXAMPLE, source='extra')
    assert ptype.key == 'bat_acoustic_v1'
    assert ptype.required_roles == ['detectors', 'passes']
    assert not ptype.is_warehoused
    assert ptype.template_key('passes') == 'bat_acoustic_v1/passes'


def test_tutorial_type_page_renders():
    page = hooks.render_type_page(EXAMPLE)
    assert '### `detectors` (Detector deployments)' in page
    assert 'Validated only; not loaded into the Warehouse.' in page


def validate_package(frictionless, descriptor_path):
    """Validate like ``frictionless validate --trusted``: the example's
    resources point at ``../schemas/``, which frictionless treats as unsafe
    unless trusted (the shipped types' examples do the same)."""
    with frictionless.system.use_context(trusted=True):
        return frictionless.validate(descriptor_path)


def test_tutorial_example_is_a_valid_package():
    frictionless = pytest.importorskip('frictionless')
    report = validate_package(
        frictionless, os.path.join(EXAMPLE, 'example', 'datapackage.json'))
    assert report.valid, report.flatten(['type', 'note'])


def test_tutorial_example_foreign_key_is_enforced(tmp_path):
    frictionless = pytest.importorskip('frictionless')
    import shutil
    work = tmp_path / 'bat_acoustic_v1'
    shutil.copytree(EXAMPLE, str(work))
    passes = work / 'example' / 'passes.csv'
    passes.write_text(passes.read_text().replace('det-03,', 'det-99,'))
    report = validate_package(frictionless,
                              str(work / 'example' / 'datapackage.json'))
    assert not report.valid
    assert 'foreign-key' in [e[0] for e in report.flatten(['type'])]
