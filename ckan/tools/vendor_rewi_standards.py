#!/usr/bin/env python3
"""Vendor a pinned commit of the REWI portal standards into the portal.

    python ckan/tools/vendor_rewi_standards.py --from ~/dev/rewi_portal-standards --ref <sha>
    python ckan/tools/vendor_rewi_standards.py --from ... --ref <sha> --type <key>

The standards live in the rewi_portal-standards repository
(github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards). There,
REWI core is ``core/`` (``core/manifest.yaml``: shared table schemas,
vocabularies, rules) and each profile is ``profiles/<id>/`` with a
``manifest.yaml`` that lists the profile's tables and says where each
table's schema comes from (``schema_from: core | profile | none``).

Each portal package type in ``TYPES`` is one profile. For each, this script
copies the files the type needs, byte for byte, out of ``git show
<ref>:<path>`` (so the working tree of the checkout does not matter), into a
flat layout in the package type directory:

    <id>-profile.bundled.json   the bundled profile (core and definitions embedded)
    schemas/        the table schema of every table the profile lists, from
                    core/table-schemas or profiles/<id>/table-schemas
    vocabularies/   every vocabulary CSV (all shared, from core/vocabularies)
    rules/          core-rules.yaml and the profile's rules
    example/        the profile's example, plus header-only CSVs for unused roles
    workbooks/      the Excel data-entry template and the filled example (.xlsx)
    LICENSE

It then:

- writes ``SHA256SUMS`` (vendored path, not the example) and
  ``VENDORED_FROM`` (repository, commit, profile, and the source path of
  every file);
- updates the profile sha256 and the commit in ``package_type.yaml``;
- copies ``scripts/checks.py`` to ``packages/standard_checks.py`` with a
  header naming the commit (the body stays verbatim; its sha256 is recorded
  in ``VENDORED_FROM``). Every type shares that module, so vendor all types
  from the same commit;
- checks that the ``resources:`` of ``package_type.yaml`` are exactly the
  profile's tables, with the schema URLs the profile names, and exits
  non-zero (after vendoring) listing what to change by hand if not.

Run the extension tests afterwards: they check every file against
SHA256SUMS and the checks module against VENDORED_FROM.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, '..', 'extensions', 'ckanext-rewi_schemas',
                   'ckanext', 'rewi_schemas')
TYPES_DIR = os.path.join(EXT, 'package_types')
CHECKS_DEST = os.path.join(EXT, 'packages', 'standard_checks.py')
REPOSITORY = 'https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards'
CHECKS = 'scripts/checks.py'
CORE_MANIFEST = 'core/manifest.yaml'

#: Portal package-type key -> (standards profile id, example directory name).
TYPES = {
    'rewi_observational_1_0_0': ('rewi-observational', 'example-tortoise'),
    'rewi_passive_acoustic_1_0_0': ('rewi-passive-acoustic', 'example-bats'),
    'rewi_camera_trap_1_0_0': ('rewi-camera-trap', 'example-deer-coyote'),
}

#: Vendored directories this script owns (emptied before each run).
OWNED_DIRS = ('schemas', 'vocabularies', 'rules', 'example', 'workbooks')
SUFFIXES = ('.json', '.csv', '.yaml', '.xlsx')

CHECKS_HEADER = '''# encoding: utf-8
# Vendored verbatim from {repo}
# scripts/checks.py at commit {sha}. Do not edit: change it in the
# standards repository and re-run ckan/tools/vendor_rewi_standards.py.
# Everything below this header is byte-identical to the vendored file.
'''


def git(source, *args):
    return subprocess.run(['git', '-C', source] + list(args), check=True,
                          capture_output=True).stdout


def show(source, sha, path):
    return git(source, 'show', '{}:{}'.format(sha, path))


def exists(source, sha, path):
    return subprocess.run(['git', '-C', source, 'cat-file', '-e',
                           '{}:{}'.format(sha, path)],
                          capture_output=True).returncode == 0


def list_dir(source, sha, path, suffixes=SUFFIXES):
    """Files directly in ``path`` at ``sha`` (none if it does not exist)."""
    if not exists(source, sha, path):
        return []
    names = git(source, 'ls-tree', '--name-only', '{}:{}'.format(sha, path)).decode().split()
    return ['{}/{}'.format(path, name) for name in names if name.endswith(suffixes)]


class Profile:
    """One standards profile at one commit, read from its manifest."""

    def __init__(self, source, sha, profile_id, example):
        self.source, self.sha, self.id = source, sha, profile_id
        self.dir = 'profiles/{}'.format(profile_id)
        manifest_path = self.dir + '/manifest.yaml'
        if not exists(source, sha, manifest_path):
            sys.exit('{} has no {}: is this the multi-profile layout (core/manifest.yaml, '
                     'profiles/<id>/manifest.yaml)?'.format(sha[:12], manifest_path))
        self.manifest = yaml.safe_load(show(source, sha, manifest_path))
        if self.manifest.get('id') != profile_id:
            sys.exit('{} names id {!r}, expected {!r}'.format(
                manifest_path, self.manifest.get('id'), profile_id))
        self.version = str(self.manifest['version'])
        self.resources = self.manifest.get('resources') or []
        if not self.resources:
            sys.exit('{} lists no resources'.format(manifest_path))
        self.bundle = '{}/profile/{}-profile.bundled.json'.format(self.dir, profile_id)
        self.example = '{}/examples/{}'.format(self.dir, example)
        core = yaml.safe_load(show(source, sha, CORE_MANIFEST))
        self.core_version = str(core['version'])
        self.base_url = yaml.safe_load(show(source, sha, 'config.yaml'))['BASE_URL']

    def schema_source(self, res):
        """Standards path of a resource's table schema, or None."""
        owner = {'core': 'core', 'profile': self.dir}.get(res['schema_from'])
        if owner is None:
            return None
        return '{}/table-schemas/{}-table-schema.json'.format(owner, res['name'])

    def schema_url(self, res):
        if res['schema_from'] == 'core':
            prefix = 'core/{}/'.format(self.core_version)
        else:
            prefix = 'profiles/{}/{}/'.format(self.id, self.version)
        return '{}{}table-schemas/{}-table-schema.json'.format(self.base_url, prefix, res['name'])

    def tables(self):
        """Manifest resources that have a table schema (the portal roles)."""
        return [res for res in self.resources if res['schema_from'] != 'none']

    def sources(self):
        """{vendored path: source path}; refuses two sources for one name."""
        wanted = [(self.bundle, '')]
        wanted += [(self.schema_source(res), 'schemas') for res in self.tables()]
        wanted += [(path, 'vocabularies') for path in
                   list_dir(self.source, self.sha, 'core/vocabularies') +
                   list_dir(self.source, self.sha, self.dir + '/vocabularies')]
        wanted += [(path, 'rules') for path in
                   list_dir(self.source, self.sha, 'core/rules') +
                   list_dir(self.source, self.sha, self.dir + '/rules')]
        wanted += [(path, 'workbooks') for path in
                   list_dir(self.source, self.sha, self.dir + '/templates')]
        wanted.append(('LICENSE', ''))
        out = {}
        for path, dest in wanted:
            if not exists(self.source, self.sha, path):
                sys.exit('{} not found at {}'.format(path, self.sha[:12]))
            name = os.path.basename(path)
            local = '{}/{}'.format(dest, name) if dest else name
            if local in out:
                sys.exit('two sources vendor to {}: {} and {}'.format(local, out[local], path))
            out[local] = path
        return out


def write_example(profile, type_dir):
    """``example/``: the profile's example, plus a header-only CSV for every
    role it does not use, so the shipped example exercises every role's
    schema."""
    out = os.path.join(type_dir, 'example')
    for path in list_dir(profile.source, profile.sha, profile.example,
                         suffixes=('.json', '.csv')):
        with open(os.path.join(out, os.path.basename(path)), 'wb') as fh:
            fh.write(show(profile.source, profile.sha, path))
    schemas = os.path.join(type_dir, 'schemas')
    for name in sorted(os.listdir(schemas)):
        target = os.path.join(out, name[:-len('-table-schema.json')] + '.csv')
        if os.path.exists(target):
            continue
        with open(os.path.join(schemas, name), encoding='utf-8') as fh:
            fields = [f['name'] for f in json.load(fh)['fields']]
        with open(target, 'w', encoding='utf-8', newline='') as fh:
            csv.writer(fh, lineterminator='\n').writerow(fields)


def check_manifest(profile, manifest):
    """Differences between package_type.yaml and the profile's tables."""
    with open(manifest, encoding='utf-8') as fh:
        data = yaml.safe_load(fh)
    problems = []
    declared = data.get('resources') or {}
    wanted = {res['name']: res for res in profile.tables()}
    for role in sorted(set(wanted) - set(declared)):
        problems.append('add resource {} (schema_url {})'.format(
            role, profile.schema_url(wanted[role])))
    for role in sorted(set(declared) - set(wanted)):
        problems.append('remove resource {}: the profile no longer lists it'.format(role))
    for role in sorted(set(wanted) & set(declared)):
        spec = declared[role] or {}
        path = 'schemas/{}-table-schema.json'.format(role)
        if spec.get('schema') != path:
            problems.append('{}: schema should be {}'.format(role, path))
        if spec.get('schema_url') != profile.schema_url(wanted[role]):
            problems.append('{}: schema_url should be {}'.format(
                role, profile.schema_url(wanted[role])))
        if bool(spec.get('required')) != bool(wanted[role]['required']):
            problems.append('{}: required should be {}'.format(
                role, str(bool(wanted[role]['required'])).lower()))
    bundle = os.path.basename(profile.bundle)
    if (data.get('profile') or {}).get('path') != bundle:
        problems.append('profile.path should be {}'.format(bundle))
    conforms = '{0}profiles/{1}/{2}/{1}-profile.json'.format(
        profile.base_url, profile.id, profile.version)
    if data.get('conforms_to') != conforms:
        problems.append('conforms_to should be {}'.format(conforms))
    return problems


def vendor_type(key, profile, checks_sha256):
    type_dir = os.path.join(TYPES_DIR, key)
    manifest = os.path.join(type_dir, 'package_type.yaml')
    if not os.path.isfile(manifest):
        sys.exit('{} does not exist: write the package type manifest first '
                 '(docs/developer/package-types.md)'.format(manifest))
    for name in OWNED_DIRS:
        path = os.path.join(type_dir, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        os.makedirs(path)
    # A previous bundled profile (another name) would be left over.
    for name in os.listdir(type_dir):
        if name.endswith('.bundled.json'):
            os.remove(os.path.join(type_dir, name))

    files = profile.sources()
    sums = []
    for local in sorted(files):
        content = show(profile.source, profile.sha, files[local])
        with open(os.path.join(type_dir, local), 'wb') as fh:
            fh.write(content)
        sums.append('{}  {}'.format(hashlib.sha256(content).hexdigest(), local))
    with open(os.path.join(type_dir, 'SHA256SUMS'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(sums) + '\n')

    with open(os.path.join(type_dir, 'VENDORED_FROM'), 'w', encoding='utf-8') as fh:
        fh.write('# Written by ckan/tools/vendor_rewi_standards.py. Do not edit.\n')
        yaml.safe_dump({
            'repository': REPOSITORY,
            'commit': profile.sha,
            'profile': {'id': profile.id, 'version': profile.version,
                        'example': profile.example},
            'checks_py': {'source': CHECKS,
                          'sha256': checks_sha256,
                          'vendored_as': 'packages/standard_checks.py'},
            'files': {local: files[local] for local in sorted(files)},
        }, fh, sort_keys=False, default_flow_style=False)

    profile_sha = hashlib.sha256(show(profile.source, profile.sha, profile.bundle)).hexdigest()
    with open(manifest, encoding='utf-8') as fh:
        text = fh.read()
    text, count = re.subn(r'(\n  sha256: )[0-9a-f]{64}', r'\g<1>' + profile_sha, text)
    if count != 1:
        sys.exit('could not find the profile sha256 line in ' + manifest)
    text, count = re.subn(r'(# Vendored from )\S+ at commit\s+(#\s*)?[0-9a-f]{40}',
                          lambda m: '{}{} at commit\n# {}'.format(
                              m.group(1), REPOSITORY.replace('https://', ''), profile.sha),
                          text)
    if count != 1:
        sys.exit('could not find the "Vendored from" comment in ' + manifest)
    with open(manifest, 'w', encoding='utf-8') as fh:
        fh.write(text)

    write_example(profile, type_dir)
    print('{}: vendored {} files of {} {}'.format(key, len(files), profile.id, profile.version))
    return check_manifest(profile, manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument('--from', dest='source', required=True,
                        help='a checkout of rewi_portal-standards')
    parser.add_argument('--ref', required=True, help='commit to vendor')
    parser.add_argument('--type', dest='types', action='append', choices=sorted(TYPES),
                        help='package type to vendor (repeatable; default: all)')
    args = parser.parse_args(argv)
    sha = git(args.source, 'rev-parse', '--verify', args.ref + '^{commit}').decode().strip()

    checks = show(args.source, sha, CHECKS)
    checks_sha256 = hashlib.sha256(checks).hexdigest()
    failed = False
    for key in args.types or sorted(TYPES):
        profile_id, example = TYPES[key]
        problems = vendor_type(key, Profile(args.source, sha, profile_id, example),
                               checks_sha256)
        for problem in problems:
            print('  package_type.yaml: {}'.format(problem), file=sys.stderr)
        failed = failed or bool(problems)

    with open(CHECKS_DEST, 'wb') as fh:
        fh.write(CHECKS_HEADER.format(repo=REPOSITORY, sha=sha).encode() + checks)
    print('vendored {} from {}'.format(', '.join(args.types or sorted(TYPES)), sha))
    if failed:
        print('Edit package_type.yaml as listed above, then run the tests.', file=sys.stderr)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
