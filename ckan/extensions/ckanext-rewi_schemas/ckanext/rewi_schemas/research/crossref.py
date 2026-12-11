# encoding: utf-8
"""Prefill paper metadata from Crossref (no CKAN imports).

``fetch_work`` calls ``https://api.crossref.org/works/{doi}``; ``to_paper``
maps Crossref's ``message`` onto the ``paper`` schema fields. Kept apart from
the action so the mapping can be tested against recorded responses without
a CKAN app, and so the HTTP call can be swapped out in tests.

Crossref asks API users to identify themselves with a contact address in the
User-Agent ("polite pool"): those requests get more reliable service and the
Crossref team can get in touch instead of blocking. The address comes from
config ``rewi.crossref.mailto``.
"""
import html
import re
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from ckanext.rewi_schemas.research.citation import format_citation
from ckanext.rewi_schemas.research.doi import (
    InvalidIdentifier,
    normalize_doi,
    normalize_orcid,
)

API_URL = 'https://api.crossref.org/works/'
DEFAULT_TIMEOUT = 10
USER_AGENT = 'REWI-Wildlife-Data-Portal/0.2 (https://github.com/RenewableEnergyWildlifeInstitute/rewi-data-portal{mailto})'

#: Creative Commons licence URL fragment -> CKAN licence id (CKAN's default
#: licence list, which ckan/config/licenses.json extends). Checked in order,
#: so the more specific by-nc / by-sa patterns win over plain by.
_LICENSE_PATTERNS = (
    ('creativecommons.org/publicdomain/zero', 'cc-zero'),
    ('creativecommons.org/licenses/by-nc', 'cc-nc'),
    ('creativecommons.org/licenses/by-sa', 'cc-by-sa'),
    ('creativecommons.org/licenses/by/', 'cc-by'),
)
#: Crossref licence content versions that describe the article itself
#: (version of record, accepted manuscript). ``tdm`` licences only cover
#: text mining and say nothing about open access.
_ARTICLE_VERSIONS = ('vor', 'am', 'unspecified')

_TAG_RE = re.compile(r'<[^>]+>')
_SPACE_RE = re.compile(r'\s+')


class CrossrefError(Exception):
    """Crossref could not be reached or answered with an error."""


class CrossrefNotFound(CrossrefError):
    """Crossref does not know this DOI (it may be a DataCite DOI)."""


def user_agent(mailto: Optional[str]) -> str:
    return USER_AGENT.format(
        mailto='; mailto:{}'.format(mailto) if mailto else '')


def fetch_work(doi: str, mailto: Optional[str] = None,
               timeout: float = DEFAULT_TIMEOUT,
               get: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Crossref's ``message`` for ``doi`` (already normalised).

    ``get`` defaults to ``requests.get``; the request always carries a
    timeout so a slow Crossref cannot tie up a web worker.
    """
    if get is None:
        import requests
        get = requests.get
    url = API_URL + quote(doi, safe='/:')
    try:
        response = get(url, headers={'User-Agent': user_agent(mailto),
                                     'Accept': 'application/json'},
                       timeout=timeout)
    except Exception as exc:  # requests' ConnectionError, Timeout, ...
        raise CrossrefError('Crossref could not be reached: {}'.format(
            exc.__class__.__name__)) from exc
    if response.status_code == 404:
        raise CrossrefNotFound(doi)
    if response.status_code != 200:
        raise CrossrefError('Crossref answered HTTP {}'.format(
            response.status_code))
    try:
        payload = response.json()
    except ValueError as exc:
        raise CrossrefError('Crossref sent a response that is not JSON') \
            from exc
    message = payload.get('message') if isinstance(payload, dict) else None
    if not isinstance(message, dict):
        raise CrossrefError('Crossref sent no work record')
    return message


def _first(values: Any) -> str:
    if isinstance(values, list):
        for value in values:
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ''
    return values.strip() if isinstance(values, str) else ''


def _plain(text: str) -> str:
    """JATS/HTML fragment -> plain text with collapsed whitespace."""
    text = _TAG_RE.sub(' ', text or '')
    return _SPACE_RE.sub(' ', html.unescape(text)).strip()


def _abstract(message: Dict[str, Any]) -> str:
    text = _plain(message.get('abstract') or '')
    if text.lower().startswith('abstract '):
        text = text[len('abstract '):]
    return text


def _year(message: Dict[str, Any]) -> str:
    for key in ('issued', 'published-print', 'published-online',
                'published', 'created'):
        parts = (message.get(key) or {}).get('date-parts') or []
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return ''


def _title(message: Dict[str, Any]) -> str:
    title = _plain(_first(message.get('title')))
    subtitle = _plain(_first(message.get('subtitle')))
    if title and subtitle and subtitle.lower() not in title.lower():
        return '{}: {}'.format(title, subtitle)
    return title


def _authors(message: Dict[str, Any]) -> List[Dict[str, str]]:
    authors = []
    for author in message.get('author') or []:
        if not isinstance(author, dict):
            continue
        name = ' '.join(part for part in (
            (author.get('given') or '').strip(),
            (author.get('family') or '').strip()) if part)
        name = name or (author.get('name') or '').strip()
        if not name:
            continue
        try:
            orcid = normalize_orcid(author.get('ORCID') or '')
        except InvalidIdentifier:
            orcid = ''
        affiliations = [a.get('name', '').strip()
                        for a in author.get('affiliation') or []
                        if isinstance(a, dict) and a.get('name')]
        authors.append({'name': name, 'orcid': orcid,
                        'affiliation': '; '.join(affiliations)})
    return authors


def license_for(message: Dict[str, Any]) -> Optional[str]:
    """CKAN licence id of the first open licence on the article, or None."""
    for entry in message.get('license') or []:
        if not isinstance(entry, dict):
            continue
        if (entry.get('content-version') or 'unspecified') \
                not in _ARTICLE_VERSIONS:
            continue
        url = (entry.get('URL') or '').lower()
        for fragment, license_id in _LICENSE_PATTERNS:
            if fragment in url:
                return license_id
    return None


def _landing_url(message: Dict[str, Any]) -> str:
    primary = ((message.get('resource') or {}).get('primary') or {})
    return (primary.get('URL') or message.get('URL') or '').strip()


def to_paper(message: Dict[str, Any], doi: str) -> Dict[str, Any]:
    """Paper form/API values prefilled from a Crossref work.

    Only fields Crossref actually knows are returned (no empty strings), so
    a client can merge the result over what the user already typed.
    """
    try:
        doi = normalize_doi(message.get('DOI') or doi)
    except InvalidIdentifier:
        doi = normalize_doi(doi)
    license_id = license_for(message)
    paper = {
        'doi': doi,
        'title': _title(message),
        'authors': _authors(message),
        'journal': _plain(_first(message.get('container-title'))),
        'year': _year(message),
        'volume': (message.get('volume') or '').strip(),
        'pages': (message.get('page') or '').strip(),
        'notes': _abstract(message),
        'url': _landing_url(message),
        'license_id': license_id or '',
        'open_access': license_id is not None,
    }
    paper['citation'] = format_citation(paper)
    return {key: value for key, value in paper.items()
            if value not in ('', [], None)}
