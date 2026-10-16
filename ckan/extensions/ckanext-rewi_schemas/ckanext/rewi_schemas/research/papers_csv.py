# encoding: utf-8
"""Read the ``ckan rewi-papers import`` CSV (plain Python, no CKAN imports).

Columns (header row required, extra columns ignored):

``doi, title, year, journal, authors, research_projects, related_datasets``

* ``authors``: names separated by ``;`` (``Doe, J.; Smith, A.``). Commas are
  kept inside a name because "Family, Given" is the usual way to write one.
* ``research_projects`` and ``related_datasets``: project or dataset names,
  ids or URLs, separated by ``;`` or ``|``.

Parsing and checking happen here so a bad file is reported row by row before
anything is created.

v1 has no bulk import of an external paper library (client decision): this
is for curated lists a sysadmin prepares, one row per paper.
"""
import csv
import io
import re
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, TextIO

from ckanext.rewi_schemas.research.citation import format_citation
from ckanext.rewi_schemas.research.doi import InvalidIdentifier, normalize_doi

COLUMNS = ('doi', 'title', 'year', 'journal', 'authors', 'research_projects',
           'related_datasets')
REQUIRED_COLUMNS = ('title',)

_LIST_SPLIT = re.compile(r'\s*[;|]\s*')
_SLUG_STRIP = re.compile(r'[^a-z0-9]+')
#: CKAN's name limit is 100 characters; the year and a de-duplicating
#: suffix are appended to the title part.
_SLUG_TITLE_LEN = 80


class CsvFormatError(ValueError):
    """The file as a whole cannot be read (no header, missing column)."""


class Row(NamedTuple):
    line: int
    paper: Dict[str, Any]
    errors: List[str]


def split_list(value: Optional[str]) -> List[str]:
    items = []
    for item in _LIST_SPLIT.split((value or '').strip()):
        item = item.strip()
        if item and item not in items:
            items.append(item)
    return items


def ref_from_url(value: str) -> str:
    """``https://portal/dataset/my-data`` -> ``my-data``; others unchanged."""
    value = value.strip().rstrip('/')
    if '://' in value:
        return value.rsplit('/', 1)[-1]
    return value


def slugify(title: str, year: str = '') -> str:
    """A CKAN dataset name from a title and year: lower-case ASCII,
    hyphen-separated, at most 100 characters, never empty."""
    slug = _SLUG_STRIP.sub('-', (title or '').lower()).strip('-')
    slug = slug[:_SLUG_TITLE_LEN].rstrip('-') or 'paper'
    if year:
        slug = '{}-{}'.format(slug, year)
    return slug


def _paper_from(record: Dict[str, str]) -> Row:
    errors = []
    title = (record.get('title') or '').strip()
    if not title:
        errors.append('title is empty')
    doi = ''
    try:
        doi = normalize_doi(record.get('doi'))
    except InvalidIdentifier as exc:
        errors.append(str(exc))
    year = (record.get('year') or '').strip()
    if year and not re.match(r'^\d{4}$', year):
        errors.append('year must be four digits, not {!r}'.format(year))
        year = ''
    paper: Dict[str, Any] = {
        'title': title,
        'doi': doi,
        'year': year,
        'journal': (record.get('journal') or '').strip(),
        'authors': [{'name': name, 'orcid': '', 'affiliation': ''}
                    for name in split_list(record.get('authors'))],
        'research_projects': [ref_from_url(ref) for ref in
                              split_list(record.get('research_projects'))],
        'related_datasets': [ref_from_url(ref) for ref in
                             split_list(record.get('related_datasets'))],
    }
    paper['citation'] = format_citation(paper)
    paper = {key: value for key, value in paper.items()
             if value not in ('', [])}
    return Row(0, paper, errors)


def read_rows(stream: TextIO) -> Iterator[Row]:
    """Rows of a CSV file opened in text mode; ``line`` is 1-based and
    counts the header, so it matches what a spreadsheet shows."""
    reader = csv.DictReader(stream)
    if not reader.fieldnames:
        raise CsvFormatError('The file is empty or has no header row.')
    header = [name.strip().lower() for name in reader.fieldnames]
    missing = [name for name in REQUIRED_COLUMNS if name not in header]
    if missing:
        raise CsvFormatError('Missing column(s): {}. Expected: {}.'.format(
            ', '.join(missing), ', '.join(COLUMNS)))
    reader.fieldnames = header
    for record in reader:
        if not any((value or '').strip() for value in record.values()
                   if isinstance(value, str)):
            continue
        row = _paper_from(record)
        yield row._replace(line=reader.line_num)


def read_text(text: str) -> List[Row]:
    return list(read_rows(io.StringIO(text)))
