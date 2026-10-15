# encoding: utf-8
"""Registry schema and loader tests. Pure Python: no CKAN stack needed."""
import os
import time

import pytest
import yaml

from ckanext.rewi_schemas.apps import registry

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, 'fixtures', 'registry.yaml')
REPO_REGISTRY = os.path.normpath(os.path.join(
    HERE, *(['..'] * 7), 'apps', 'registry.yaml'))


def _valid_entry(**overrides):
    entry = {
        'slug': 'demo',
        'title': 'Demo',
        'description': 'A demo app.',
        'upstream': 'app-demo:3838',
        'audience': 'logged_in',
        'db_role': 'none',
        'thumbnail': 'demo.png',
        'healthcheck': '/healthz',
        'docs': 'docs/user/demo.md',
    }
    entry.update(overrides)
    return entry


def test_fixture_registry_is_valid():
    with open(FIXTURE) as f:
        assert registry.validate(yaml.safe_load(f)) == []


@pytest.mark.skipif(not os.path.isfile(REPO_REGISTRY),
                    reason='repo apps/registry.yaml not present (installed copy)')
def test_repo_registry_is_valid_and_lists_the_v1_apps():
    apps = {a['slug']: a for a in registry.load_strict(REPO_REGISTRY)}
    assert apps['solar-camtrap-sim']['audience'] == 'logged_in'
    assert apps['solar-camtrap-sim']['upstream'] == 'app-solar-sim:3838'
    assert apps['solar-camtrap-sim']['db_role'] == 'wh_app'
    assert apps['covariates']['audience'] == 'logged_in'
    assert apps['covariates']['upstream'] == 'app-spatcovext:3838'
    assert apps['covariates']['db_role'] == 'none'


def test_valid_entry_passes():
    assert registry.validate([_valid_entry()]) == []


@pytest.mark.parametrize('field', [
    'slug', 'title', 'description', 'upstream', 'audience', 'db_role',
    'thumbnail', 'healthcheck', 'docs'])
def test_schema_rejects_missing_required_field(field):
    entry = _valid_entry()
    del entry[field]
    errors = registry.validate([entry])
    assert any(field in e for e in errors), errors


@pytest.mark.parametrize('field,value', [
    ('audience', 'admins'),
    ('audience', 'sysadmin'),
    ('db_role', 'wh_loader'),          # apps must never get a writer role
    ('db_role', 'wh_trainer'),
    ('slug', 'Has-Caps'),
    ('slug', 'trailing-'),
    ('slug', '../escape'),
    ('slug', 'two words'),
    # Values interpolated into the Caddyfile must not be able to inject
    # directives: whitespace, braces, newlines.
    ('upstream', 'app:3838 {\n}'),
    ('upstream', 'app-demo'),
    ('upstream', 'http://app-demo:3838'),
    ('healthcheck', 'healthz'),
    ('healthcheck', '/health z'),
    ('healthcheck', '/healthz}\nrespond 200'),
    ('docs', '/etc/passwd'),
    ('docs', 'http://insecure.example.org/'),
    ('thumbnail', '../secret.png'),
    ('thumbnail', 'thumb.exe'),
    ('enabled', 'yes'),
])
def test_schema_rejects_bad_values(field, value):
    errors = registry.validate([_valid_entry(**{field: value})])
    assert errors, '{}={!r} should be rejected'.format(field, value)


def test_schema_rejects_unknown_keys():
    errors = registry.validate([_valid_entry(audiance='public')])
    assert any('audiance' in e for e in errors)


def test_schema_rejects_non_list_document():
    assert registry.validate({'apps': []})


def test_duplicate_slugs_rejected():
    errors = registry.validate([_valid_entry(), _valid_entry(title='Other')])
    assert any('duplicate slug' in e for e in errors)


def test_error_messages_locate_the_entry():
    errors = registry.validate([_valid_entry(), _valid_entry(slug='x', audience='nope')])
    assert any(e.startswith('[1].audience') for e in errors), errors


def test_load_strict_raises_with_all_errors(tmp_path):
    path = tmp_path / 'registry.yaml'
    path.write_text(yaml.safe_dump([
        _valid_entry(audience='nope'),
        _valid_entry(slug='b', db_role='root'),
    ]))
    with pytest.raises(registry.RegistryError) as exc:
        registry.load_strict(str(path))
    assert len(exc.value.errors) == 2


def test_load_strict_applies_defaults(tmp_path):
    path = tmp_path / 'registry.yaml'
    path.write_text(yaml.safe_dump([_valid_entry()]))
    entry = registry.load_strict(str(path))[0]
    assert entry['enabled'] is True
    assert entry['icon']


def test_empty_document_is_empty_registry(tmp_path):
    path = tmp_path / 'registry.yaml'
    path.write_text('# nothing yet\n')
    assert registry.load_strict(str(path)) == []


def test_load_lenient_skips_only_bad_entries(tmp_path):
    path = tmp_path / 'registry.yaml'
    path.write_text(yaml.safe_dump([
        _valid_entry(slug='good'),
        _valid_entry(slug='bad', audience='everyone'),
        _valid_entry(slug='good', title='duplicate'),
    ]))
    apps = registry.load_lenient(str(path))
    assert [a['slug'] for a in apps] == ['good']
    assert apps[0]['title'] == 'Demo'


@pytest.mark.parametrize('content', ['- [unclosed', '{apps: 1}', 'just a string'])
def test_load_lenient_fails_closed_on_broken_document(tmp_path, content):
    path = tmp_path / 'registry.yaml'
    path.write_text(content)
    assert registry.load_lenient(str(path)) == []


def test_load_lenient_missing_file(tmp_path):
    assert registry.load_lenient(str(tmp_path / 'absent.yaml')) == []


def test_cached_registry_reloads_on_change_and_hides_disabled(tmp_path):
    path = tmp_path / 'registry.yaml'
    path.write_text(yaml.safe_dump([_valid_entry(slug='one')]))
    cached = registry.CachedRegistry(str(path))
    assert cached.get('one')['slug'] == 'one'
    assert cached.get('two') is None

    path.write_text(yaml.safe_dump([
        _valid_entry(slug='one', enabled=False),
        _valid_entry(slug='two'),
    ]))
    # Guarantee a different mtime even on coarse-grained filesystems.
    stat = os.stat(str(path))
    os.utime(str(path), ns=(stat.st_atime_ns, stat.st_mtime_ns + 10 ** 9))

    assert cached.get('one') is None, 'disabled apps must not authorise'
    assert cached.get('two')['slug'] == 'two'
    assert [a['slug'] for a in cached.entries()] == ['one', 'two']


def test_cached_registry_does_not_reparse_unchanged_file(tmp_path, monkeypatch):
    path = tmp_path / 'registry.yaml'
    path.write_text(yaml.safe_dump([_valid_entry()]))
    cached = registry.CachedRegistry(str(path))
    cached.apps()
    calls = []
    monkeypatch.setattr(registry, 'load_lenient',
                        lambda p: calls.append(p) or [])
    time.sleep(0.01)
    cached.apps()
    assert calls == []
