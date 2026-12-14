"""The tier labels are Public, Restricted Access and Private (client decision
2026-12-14, architecture.md 6.1).

The upper-case names PUBLIC, PRIVATE and META-ONLY are retired from the
portal's templates and from the docs. They survive only where they are not
labels: the client's brief quoted verbatim (``> `` lines on the Requirements
page), code spans and code blocks (stored values, constants) and DCAT IRIs
such as ``.../access-right/PUBLIC``.
"""
import glob
import os
import re

import hooks

ROOT = hooks.REPO_ROOT
EXT = os.path.join(ROOT, hooks.EXTENSION_PKG)

#: An upper-case tier name standing as a word. ``/`` before it is an IRI
#: path segment, ``_`` and letters make it part of an identifier
#: (``NON_PUBLIC``, ``CKAN_RECAPTCHA_PUBLICKEY``).
LABEL = re.compile(r'(?<![\w/#-])(PUBLIC|PRIVATE|META-ONLY)(?![\w/-])')
CODE_SPAN = re.compile(r'(`+).+?\1')
FENCE = re.compile(r'\s*(```+|~~~+)')


def _markdown_hits(text):
    """(line number, line) of every label outside code and brief quotes."""
    hits, fence = [], None
    for number, line in enumerate(text.splitlines(), 1):
        opened = FENCE.match(line)
        if opened:
            if fence is None:
                fence = opened.group(1)
            elif line.strip().startswith(fence):
                fence = None
            continue
        if fence is not None or line.lstrip().startswith('>'):
            continue
        if LABEL.search(CODE_SPAN.sub('', line)):
            hits.append((number, line.strip()))
    return hits


def _plain_hits(text):
    return [(number, line.strip())
            for number, line in enumerate(text.splitlines(), 1)
            if LABEL.search(line)]


def _ini_comment_hits(text):
    # The fragments' comments become the configuration reference.
    return [(number, line.strip())
            for number, line in enumerate(text.splitlines(), 1)
            if line.lstrip().startswith('#') and LABEL.search(line)]


def _files():
    """(path, checker) for every file whose text users or readers see."""
    md = glob.glob(os.path.join(ROOT, 'docs', '**', '*.md'), recursive=True)
    md += glob.glob(os.path.join(EXT, 'theme', 'content', '*.md'))
    md += glob.glob(os.path.join(EXT, 'package_types', '*', 'README.md'))
    plain = glob.glob(os.path.join(ROOT, 'docs', 'diagrams', '*.mmd'))
    plain += glob.glob(os.path.join(EXT, 'schemas', '*.json'))
    for pattern in ('*.html', '*.txt'):
        plain += [p for p in glob.glob(os.path.join(EXT, '**', 'templates',
                                                    '**', pattern),
                                       recursive=True)
                  if os.sep + 'tests' + os.sep not in p]
    ini = glob.glob(os.path.join(ROOT, 'ckan', 'config', 'ckan.ini.d',
                                 '*.ini'))
    return ([(p, _markdown_hits) for p in md]
            + [(p, _plain_hits) for p in plain]
            + [(p, _ini_comment_hits) for p in ini])


def test_the_scan_finds_files():
    paths = [p for p, _ in _files()]
    assert any(p.endswith(os.path.join('docs', 'architecture.md'))
               for p in paths)
    assert any(p.endswith('.html') for p in paths)


def test_markdown_rule_exemptions():
    text = '\n'.join([
        '> The brief: PUBLIC: CC-A, META-ONLY: ..., and PRIVATE: ...',
        'The stored value `PUBLIC` and <http://x/access-right/PUBLIC>.',
        '```', 'PRIVATE = "private"', '```',
        'NON_PUBLIC and CKAN_RECAPTCHA_PUBLICKEY are identifiers.',
        'A META-ONLY dataset.',
    ])
    assert _markdown_hits(text) == [(7, 'A META-ONLY dataset.')]


def test_no_upper_case_tier_labels():
    found = []
    for path, check in _files():
        with open(path, encoding='utf-8') as fh:
            for number, line in check(fh.read()):
                found.append('{}:{}: {}'.format(
                    os.path.relpath(path, ROOT), number, line[:100]))
    assert not found, (
        'Write the tiers as Public, Restricted Access and Private:\n'
        + '\n'.join(found))
