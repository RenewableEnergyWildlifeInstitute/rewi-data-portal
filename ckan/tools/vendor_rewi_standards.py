#!/usr/bin/env python3
"""Vendor a pinned commit of the REWI portal standards into the portal.

    python ckan/tools/vendor_rewi_standards.py --from ~/dev/rewi_portal-standards --ref <sha>

The standards live in the rewi_portal-standards repository
(github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards). This
script copies the files the REWI Solar Observational package type needs,
byte for byte, out of ``git show <ref>:<path>`` (so the working tree of the
checkout does not matter), into a flat layout in the package type directory:

    rewi-solar-observational-profile.bundled.json   the profile
    schemas/        every table schema (core and plot)
    vocabularies/   every vocabulary CSV (all shared, from core/vocabularies)
    rules/          core-rules.yaml, plot-rules.yaml
    example/        the tortoise example, plus header-only CSVs for unused roles
    workbooks/      the Excel data-entry template and the filled example (.xlsx)
    LICENSE

It then:

- writes ``SHA256SUMS`` (vendored path, not the example) and
  ``VENDORED_FROM`` (repository, commit, and the source path of every file);
- updates the profile sha256 and the commit in ``package_type.yaml``;
- copies ``scripts/checks.py`` to ``packages/standard_checks.py`` with a
  header naming the commit (the body stays verbatim; its sha256 is recorded
  in ``VENDORED_FROM``).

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
TYPE_KEY = 'rewi_solar_observational_1_0_0'
TYPE_DIR = os.path.join(EXT, 'package_types', TYPE_KEY)
CHECKS_DEST = os.path.join(EXT, 'packages', 'standard_checks.py')
REPOSITORY = 'https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards'
PROFILE = 'profiles/rewi-solar-observational/profile/rewi-solar-observational-profile.bundled.json'
EXAMPLE = 'profiles/rewi-solar-observational/examples/example-tortoise'
CHECKS = 'scripts/checks.py'

#: (source directory or file in the standards repository, vendored directory).
#: A directory's *.json, *.csv, *.yaml and *.xlsx files are copied flat.
WANTED = [
    (PROFILE, ''),
    ('core/table-schemas', 'schemas'),
    ('profiles/rewi-solar-observational/table-schemas', 'schemas'),
    ('core/vocabularies', 'vocabularies'),
    ('core/rules', 'rules'),
    ('profiles/rewi-solar-observational/rules', 'rules'),
    ('profiles/rewi-solar-observational/templates', 'workbooks'),
    ('LICENSE', ''),
]
#: Vendored directories this script owns (emptied before each run).
OWNED_DIRS = ('schemas', 'vocabularies', 'rules', 'example', 'workbooks')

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


def list_dir(source, sha, path, suffixes=('.json', '.csv', '.yaml', '.xlsx')):
    names = git(source, 'ls-tree', '--name-only', '{}:{}'.format(sha, path)).decode().split()
    return ['{}/{}'.format(path, name) for name in names if name.endswith(suffixes)]


def sources(source, sha):
    """{vendored path: source path}; refuses two sources for one name."""
    out = {}
    for src, dest in WANTED:
        is_dir = not os.path.splitext(src)[1] and src != 'LICENSE'
        for path in (list_dir(source, sha, src) if is_dir else [src]):
            local = os.path.join(dest, os.path.basename(path)) if dest else os.path.basename(path)
            if local in out:
                sys.exit('two sources vendor to {}: {} and {}'.format(local, out[local], path))
            out[local] = path
    return out


def write_example(source, sha):
    """``example/``: the standards' tortoise example, plus a header-only CSV
    for every role it does not use, so the shipped example exercises every
    role's schema."""
    out = os.path.join(TYPE_DIR, 'example')
    for path in list_dir(source, sha, EXAMPLE, suffixes=('.json', '.csv')):
        with open(os.path.join(out, os.path.basename(path)), 'wb') as fh:
            fh.write(show(source, sha, path))
    schemas = os.path.join(TYPE_DIR, 'schemas')
    for name in sorted(os.listdir(schemas)):
        target = os.path.join(out, name[:-len('-table-schema.json')] + '.csv')
        if os.path.exists(target):
            continue
        with open(os.path.join(schemas, name), encoding='utf-8') as fh:
            fields = [f['name'] for f in json.load(fh)['fields']]
        with open(target, 'w', encoding='utf-8', newline='') as fh:
            csv.writer(fh, lineterminator='\n').writerow(fields)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument('--from', dest='source', required=True,
                        help='a checkout of rewi_portal-standards')
    parser.add_argument('--ref', required=True, help='commit to vendor')
    args = parser.parse_args(argv)
    sha = git(args.source, 'rev-parse', '--verify', args.ref + '^{commit}').decode().strip()

    for name in OWNED_DIRS:
        path = os.path.join(TYPE_DIR, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        os.makedirs(path)

    files = sources(args.source, sha)
    sums = []
    for local in sorted(files):
        content = show(args.source, sha, files[local])
        with open(os.path.join(TYPE_DIR, local), 'wb') as fh:
            fh.write(content)
        sums.append('{}  {}'.format(hashlib.sha256(content).hexdigest(), local))
    with open(os.path.join(TYPE_DIR, 'SHA256SUMS'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(sums) + '\n')

    checks = show(args.source, sha, CHECKS)
    with open(os.path.join(TYPE_DIR, 'VENDORED_FROM'), 'w', encoding='utf-8') as fh:
        fh.write('# Written by ckan/tools/vendor_rewi_standards.py. Do not edit.\n')
        yaml.safe_dump({
            'repository': REPOSITORY,
            'commit': sha,
            'checks_py': {'source': CHECKS,
                          'sha256': hashlib.sha256(checks).hexdigest(),
                          'vendored_as': 'packages/standard_checks.py'},
            'files': {local: files[local] for local in sorted(files)},
        }, fh, sort_keys=False, default_flow_style=False)

    profile_sha = hashlib.sha256(show(args.source, sha, PROFILE)).hexdigest()
    manifest = os.path.join(TYPE_DIR, 'package_type.yaml')
    with open(manifest, encoding='utf-8') as fh:
        text = fh.read()
    text, count = re.subn(r'(\n  sha256: )[0-9a-f]{64}', r'\g<1>' + profile_sha, text)
    if count != 1:
        sys.exit('could not find the profile sha256 line in ' + manifest)
    text, count = re.subn(r'(# Vendored from )\S+ at commit\s+(#\s*)?[0-9a-f]{40}',
                          lambda m: '{}{} at commit\n# {}'.format(
                              m.group(1), REPOSITORY.replace('https://', ''), sha), text)
    if count != 1:
        sys.exit('could not find the "Vendored from" comment in ' + manifest)
    with open(manifest, 'w', encoding='utf-8') as fh:
        fh.write(text)

    write_example(args.source, sha)

    with open(CHECKS_DEST, 'wb') as fh:
        fh.write(CHECKS_HEADER.format(repo=REPOSITORY, sha=sha).encode() + checks)
    print('vendored {} files from {}'.format(len(files), sha))
    return 0


if __name__ == '__main__':
    sys.exit(main())
