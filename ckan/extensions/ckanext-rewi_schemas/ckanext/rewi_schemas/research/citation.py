# encoding: utf-8
"""Plain-text paper citations (plain Python, no CKAN imports).

One deliberately simple author-date style, generated rather than typed so
every paper card and page reads the same way and so a corrected author list
or volume is reflected without anyone remembering to edit the citation:

    Doe, J., Smith, A. and Lee, B. (2021). Title. Journal, 12, 34-56.
    https://doi.org/10.1002/jwmg.22001

The input is a paper dict as package_show returns it (``authors`` a list of
``{name, orcid, affiliation}``), or the same values gathered from a form.
"""
import json
from typing import Any, Dict, Iterable, List

from ckanext.rewi_schemas.research.doi import doi_url

#: Authors listed before "et al."; long consortium author lists otherwise
#: swamp a search card.
MAX_AUTHORS = 6


def author_names(authors: Any) -> List[str]:
    """Names from the ``authors`` value, in order, blanks dropped.

    Accepts the list of dicts package_show returns, the JSON text stored in
    the extra, or a plain list of names (CSV import).
    """
    if isinstance(authors, str):
        try:
            authors = json.loads(authors)
        except ValueError:
            authors = [part for part in authors.split(';')]
    names = []
    for author in authors or ():
        name = author.get('name') if isinstance(author, dict) else author
        name = (name or '').strip() if isinstance(name, str) else ''
        if name:
            names.append(name)
    return names


def _join_authors(names: List[str]) -> str:
    if not names:
        return ''
    if len(names) > MAX_AUTHORS:
        return ', '.join(names[:MAX_AUTHORS]) + ' et al.'
    if len(names) == 1:
        return names[0]
    return ', '.join(names[:-1]) + ' and ' + names[-1]


def _sentence(text: str) -> str:
    """``text`` ending in exactly one full stop (titles may end in ? or !)."""
    text = text.strip()
    if not text:
        return ''
    return text if text[-1] in '.?!' else text + '.'


def _clean(value: Any) -> str:
    return str(value).strip() if value not in (None, '') else ''


def format_citation(paper: Dict[str, Any]) -> str:
    """Citation text for a paper dict; '' when there is not even a title."""
    title = _clean(paper.get('title'))
    if not title:
        return ''
    parts: List[str] = []
    authors = _join_authors(author_names(paper.get('authors')))
    year = _clean(paper.get('year'))
    head = authors
    if year:
        head = '{} ({})'.format(head, year) if head else '({})'.format(year)
    if head:
        parts.append(_sentence(head))
    parts.append(_sentence(title))

    source_bits: Iterable[str] = [
        _clean(paper.get('journal')),
        _clean(paper.get('volume')),
        _clean(paper.get('pages')),
    ]
    source = ', '.join(bit for bit in source_bits if bit)
    if source:
        parts.append(_sentence(source))

    link = doi_url(_clean(paper.get('doi')))
    if link:
        parts.append(link)
    return ' '.join(parts)
