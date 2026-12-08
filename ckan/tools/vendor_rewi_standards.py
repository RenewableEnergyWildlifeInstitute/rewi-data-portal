#!/usr/bin/env python3
"""Vendor a pinned commit of the REWI portal standards into the portal.

    python ckan/tools/vendor_rewi_standards.py --from ~/dev/ckanext-rewi_schemas --ref <sha>

The standards live in ``standards/`` of the ckanext-rewi_schemas repository
(github.com/RenewableEnergyWildlifeInstitute/ckanext-rewi_schemas). This
script copies the files the SolSource Established Plot package type needs,
byte for byte and with no rewriting, out of ``git show <ref>:<path>`` (so the
working tree of the checkout does not matter), then:

- writes ``standards/VENDORED_FROM`` (repository and commit) and
  ``standards/SHA256SUMS`` in the package type directory;
- updates the profile sha256 in ``package_type.yaml``;
- copies ``standards/scripts/checks.py`` to ``packages/standard_checks.py``
  with a header naming the commit (the body stays verbatim).

Run the extension tests afterwards: they check every file against
SHA256SUMS and the checks module against the vendored checks.py.
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, '..', 'extensions', 'ckanext-rewi_schemas',
                   'ckanext', 'rewi_schemas')
TYPE_KEY = 'solsource_plot_1_0_0'
TYPE_DIR = os.path.join(EXT, 'package_types', TYPE_KEY)
DEST = os.path.join(TYPE_DIR, 'standards')
CHECKS_DEST = os.path.join(EXT, 'packages', 'standard_checks.py')
REPOSITORY = 'https://github.com/RenewableEnergyWildlifeInstitute/ckanext-rewi_schemas'
PROFILE = 'profiles/solsource-plot/profile/solsource-plot-profile.bundled.json'

#: Paths under standards/ to vendor. Directories are copied whole (*.json,
#: *.csv, *.yaml files directly inside them).
WANTED = [
    PROFILE,
    'core/table-schemas',
    'core/vocabularies',
    'core/rules',
    'profiles/solsource-plot/table-schemas',
    'profiles/solsource-plot/vocabularies',
    'profiles/solsource-plot/rules',
    'profiles/solsource-plot/examples/example-tortoise',
    'scripts/checks.py',
    'LICENSE',
]

CHECKS_HEADER = '''# encoding: utf-8
# Vendored verbatim from {repo}
# standards/scripts/checks.py at commit {sha}. Do not edit: change it in the
# standards repository and re-run ckan/tools/vendor_rewi_standards.py.
# Everything below this header is byte-identical to the vendored file.
'''


def git(source, *args):
    return subprocess.run(['git', '-C', source] + list(args), check=True,
                          capture_output=True).stdout


def list_files(source, ref, path):
    out = git(source, 'ls-tree', '--name-only', '{}:standards/{}'.format(ref, path)) \
        if not path.endswith(('.json', '.py')) and path != 'LICENSE' else None
    if out is None:
        return [path]
    names = out.decode().split()
    return ['{}/{}'.format(path, name) for name in names
            if name.endswith(('.json', '.csv', '.yaml'))]


def write_example():
    """``example/`` for the registry: the standards' tortoise example, plus
    a header-only CSV for every optional role it does not use, so the
    shipped example exercises every role's schema."""
    import csv
    import json
    import shutil
    src = os.path.join(DEST, 'profiles', 'solsource-plot', 'examples', 'example-tortoise')
    out = os.path.join(TYPE_DIR, 'example')
    if os.path.isdir(out):
        shutil.rmtree(out)
    shutil.copytree(src, out)
    for base in ('core', os.path.join('profiles', 'solsource-plot')):
        schemas = os.path.join(DEST, base, 'table-schemas')
        for name in sorted(os.listdir(schemas)):
            role = name[:-len('-table-schema.json')]
            target = os.path.join(out, role + '.csv')
            if os.path.exists(target):
                continue
            with open(os.path.join(schemas, name), encoding='utf-8') as fh:
                fields = [f['name'] for f in json.load(fh)['fields']]
            with open(target, 'w', encoding='utf-8', newline='') as fh:
                csv.writer(fh, lineterminator='\n').writerow(fields)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument('--from', dest='source', required=True,
                        help='a checkout of ckanext-rewi_schemas')
    parser.add_argument('--ref', required=True, help='commit to vendor')
    args = parser.parse_args(argv)
    sha = git(args.source, 'rev-parse', '--verify', args.ref + '^{commit}').decode().strip()

    files = []
    for wanted in WANTED:
        files.extend(list_files(args.source, sha, wanted))
    sums = []
    for rel in sorted(files):
        content = git(args.source, 'show', '{}:standards/{}'.format(sha, rel))
        target = os.path.join(DEST, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as fh:
            fh.write(content)
        sums.append('{}  {}'.format(hashlib.sha256(content).hexdigest(), rel))
    with open(os.path.join(DEST, 'SHA256SUMS'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(sums) + '\n')
    with open(os.path.join(DEST, 'VENDORED_FROM'), 'w', encoding='utf-8') as fh:
        fh.write('repository: {}\ncommit: {}\npath: standards/\n'.format(REPOSITORY, sha))

    profile_sha = hashlib.sha256(
        git(args.source, 'show', '{}:standards/{}'.format(sha, PROFILE))).hexdigest()
    manifest = os.path.join(TYPE_DIR, 'package_type.yaml')
    with open(manifest, encoding='utf-8') as fh:
        text = fh.read()
    text, count = re.subn(r'(\n  sha256: )[0-9a-f]{64}', r'\g<1>' + profile_sha, text)
    if count != 1:
        sys.exit('could not find the profile sha256 line in ' + manifest)
    text = re.sub(r'(# Vendored from standards/ at commit )[0-9a-f]{40}',
                  r'\g<1>' + sha, text)
    with open(manifest, 'w', encoding='utf-8') as fh:
        fh.write(text)

    write_example()

    checks = git(args.source, 'show', '{}:standards/scripts/checks.py'.format(sha))
    with open(CHECKS_DEST, 'wb') as fh:
        fh.write(CHECKS_HEADER.format(repo=REPOSITORY, sha=sha).encode() + checks)
    print('vendored {} files from {}'.format(len(files), sha))
    return 0


if __name__ == '__main__':
    sys.exit(main())
