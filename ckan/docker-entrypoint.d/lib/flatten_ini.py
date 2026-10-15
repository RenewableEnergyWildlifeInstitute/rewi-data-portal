"""Normalise one ckan.ini fragment so `ckan config-tool -f` merges it intact.

The REWI image builds its ckan.ini by merging the fragments in
/srv/app/config/ckan.ini.d/ in lexical order (architecture.md section 3). Two
properties of `ckan config-tool -f` make raw fragments unsafe to pass through:

* It keeps only the first physical line of a multi-line value. The plugin
  line and ``scheming.dataset_schemas`` are naturally written over several
  lines, and losing the tail would silently drop plugins or schemas.
* It needs a section header; a fragment written as bare ``key = value`` lines
  would be rejected.

So this script joins continuation lines with single spaces, puts header-less
keys under ``[app:main]``, and writes the result to stdout. Values are copied
verbatim otherwise: ``%(CKAN_...)s`` placeholders must survive, because CKAN
resolves them at load time from the container's ``CKAN_*`` environment.

Usage: python3 flatten_ini.py FRAGMENT.ini > flat.ini
Exit status 2 means the fragment is malformed; the caller treats that as fatal.
"""
import configparser
import sys

DEFAULT_SECTION = 'app:main'


class FragmentError(Exception):
    """A fragment that cannot be merged safely."""


def _parser():
    """A ConfigParser that keeps keys and placeholders exactly as written.

    No interpolation (``%(...)s`` stays literal), case preserved (CKAN keys
    such as ``SECRET_KEY`` are case-sensitive), and duplicate keys rejected so
    a typo cannot shadow an earlier setting without anyone noticing.
    """
    parser = configparser.ConfigParser(
        interpolation=None,
        strict=True,
        empty_lines_in_values=False,
        default_section='__rewi_no_default__',
    )
    parser.optionxform = str
    return parser


def _with_section_header(text):
    """Prefix ``[app:main]`` when the first meaningful line is not a header."""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(('#', ';')):
            continue
        if stripped.startswith('['):
            return text
        break
    return f'[{DEFAULT_SECTION}]\n{text}'


def flatten(text):
    """Return ``text`` as an ini string with every value on one line."""
    parser = _parser()
    try:
        parser.read_string(_with_section_header(text))
    except configparser.Error as exc:
        raise FragmentError(str(exc))

    out = []
    for section in parser.sections():
        out.append(f'[{section}]')
        for key, value in parser.items(section, raw=True):
            joined = ' '.join(part.strip() for part in value.splitlines()
                              if part.strip())
            out.append(f'{key} = {joined}')
        out.append('')
    return '\n'.join(out)


def main(argv):
    if len(argv) != 2:
        sys.stderr.write('usage: flatten_ini.py FRAGMENT.ini\n')
        return 2
    try:
        with open(argv[1]) as fragment:
            sys.stdout.write(flatten(fragment.read()))
    except (OSError, FragmentError) as exc:
        sys.stderr.write(f'flatten_ini: {argv[1]}: {exc}\n')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
