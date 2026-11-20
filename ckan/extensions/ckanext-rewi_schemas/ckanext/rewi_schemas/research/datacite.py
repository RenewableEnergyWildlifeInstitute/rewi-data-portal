# encoding: utf-8
"""DataCite: the metadata of a DOI the portal mints, and the REST API calls
(plain Python, no CKAN imports; minting.py is the CKAN side).

The portal registers DOIs for its own datasets and papers with the
DataCite REST API (JSON:API, https://support.datacite.org/docs/api):

- ``POST /dois`` with only the prefix creates a *draft* DOI; DataCite picks
  a random suffix. A draft does not resolve and can be deleted.
- ``PUT /dois/{doi}`` with ``event: publish`` makes it *findable*: it
  resolves and is indexed, and it can never be deleted again.
- ``PUT`` with new attributes updates the metadata; ``event: hide`` moves a
  findable DOI to *registered* (it still resolves, but is no longer
  indexed): the withdrawal of a record.
- ``DELETE /dois/{doi}`` removes a draft.

What is sent is decided here and nowhere else: :func:`build_metadata` reads
an explicit list of fields from the record *as an anonymous visitor sees
it* (the caller passes that view), because DataCite metadata is public,
copied by mirrors and cannot be recalled. Contact and maintainer emails,
file URLs and exact locations are never sent; places are state names only.
"""
import hashlib
import json
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import quote, urlparse

from ckanext.rewi_schemas.research.doi import (
    InvalidIdentifier,
    normalize_orcid,
)

TEST_API_URL = 'https://api.test.datacite.org'
PRODUCTION_HOSTS = frozenset(['api.datacite.org'])
DEFAULT_TIMEOUT = 15
SCHEMA_VERSION = 'http://datacite.org/schema/kernel-4'
JSON_API = 'application/vnd.api+json'

#: DataCite's mandatory properties (Metadata Schema 4, section 2.1), as the
#: JSON attribute names :func:`missing_properties` checks.
MANDATORY = ('creators', 'titles', 'publisher', 'publicationYear', 'types')

#: Record type -> (resourceTypeGeneral, resourceType).
RESOURCE_TYPES = {
    'dataset': ('Dataset', 'Dataset'),
    'paper': ('Text', 'Report'),
}

LICENSE_URIS = {
    'cc-by': 'https://creativecommons.org/licenses/by/4.0/',
    'cc-by-sa': 'https://creativecommons.org/licenses/by-sa/4.0/',
    'cc-zero': 'https://creativecommons.org/publicdomain/zero/1.0/',
    'cc-nc': 'https://creativecommons.org/licenses/by-nc/4.0/',
    'odc-by': 'https://opendatacommons.org/licenses/by/1-0/',
}


class DataCiteError(Exception):
    """DataCite could not be reached, refused a call, or minting is not
    configured. The message is safe to show to a sysadmin: it never
    contains the password."""


# -- configuration ------------------------------------------------------------

class Settings(object):
    """What the client needs, read from CKAN config by minting.py."""

    def __init__(self, api_url: str, prefix: str, repository_id: str,
                 password: str, publisher: str, publisher_ror: str = '',
                 site_url: str = '', production_site_url: str = '',
                 timeout: float = DEFAULT_TIMEOUT):
        self.api_url = (api_url or TEST_API_URL).rstrip('/')
        self.prefix = (prefix or '').strip()
        self.repository_id = (repository_id or '').strip()
        self.password = password or ''
        self.publisher = (publisher or '').strip()
        self.publisher_ror = (publisher_ror or '').strip()
        self.site_url = (site_url or '').rstrip('/')
        self.production_site_url = (production_site_url or '').rstrip('/')
        self.timeout = timeout

    @property
    def is_production(self) -> bool:
        return (urlparse(self.api_url).hostname or '') in PRODUCTION_HOSTS

    def problems(self) -> List[str]:
        """Why minting cannot run with these settings ([] when it can)."""
        out = []
        for name, value in (('rewi.doi.prefix', self.prefix),
                            ('rewi.doi.repository_id', self.repository_id),
                            ('REWI_DATACITE_PASSWORD', self.password),
                            ('rewi.doi.publisher', self.publisher)):
            if not value:
                out.append('{} is not set'.format(name))
        if self.prefix and not self.prefix.startswith('10.'):
            out.append('rewi.doi.prefix must look like 10.12345')
        if self.is_production and (
                not self.production_site_url
                or self.site_url != self.production_site_url):
            # A staging copy of the production database would otherwise
            # repoint real DOIs at staging.
            out.append('the production DataCite API is configured, but '
                       'ckan.site_url ({}) is not rewi.doi.production_'
                       'site_url ({})'.format(
                           self.site_url or '-',
                           self.production_site_url or '-'))
        return out

    def landing_url(self, doi: str) -> str:
        """The URL a DOI resolves to: the portal's own /doi/ route, which
        redirects to the record (by id, so renames do not matter) or shows
        its tombstone. Registered once and never changed."""
        return '{}/doi/{}'.format(self.site_url, doi)


# -- metadata -----------------------------------------------------------------

def _text(value: Any) -> str:
    return str(value).strip() if value not in (None, '') else ''


def _list(value: Any) -> List[str]:
    if value in (None, ''):
        return []
    if isinstance(value, str):
        try:
            loaded = json.loads(value)
        except ValueError:
            return [value.strip()] if value.strip() else []
        value = loaded if isinstance(loaded, list) else [value]
    return [_text(v) for v in value if _text(v)]


def _records(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [v for v in (value or []) if isinstance(v, dict)]


def _person(name: str, orcid: str = '', affiliation: str = '') -> Dict[str, Any]:
    creator: Dict[str, Any] = {'name': name, 'nameType': 'Personal'}
    if ',' in name:
        family, given = [p.strip() for p in name.split(',', 1)]
        if family and given:
            creator.update(familyName=family, givenName=given)
    if orcid:
        try:
            bare = normalize_orcid(orcid)
        except InvalidIdentifier:
            bare = ''
        if bare:
            creator['nameIdentifiers'] = [{
                'nameIdentifier': 'https://orcid.org/' + bare,
                'nameIdentifierScheme': 'ORCID',
                'schemeUri': 'https://orcid.org'}]
    if affiliation:
        creator['affiliation'] = [{'name': affiliation}]
    return creator


def creators(pkg: Dict[str, Any], org_title: str = '') -> List[Dict[str, Any]]:
    """A paper's authors (with ORCID iD and affiliation); a dataset's
    ``author`` split on ';'; otherwise the owning organization."""
    out = []
    for author in _records(pkg.get('authors')):
        name = _text(author.get('name'))
        if name:
            out.append(_person(name, _text(author.get('orcid')),
                               _text(author.get('affiliation'))))
    if not out:
        for name in _text(pkg.get('author')).split(';'):
            if name.strip():
                out.append(_person(name.strip()))
    if not out and org_title:
        out.append({'name': org_title, 'nameType': 'Organizational'})
    return out


def _state_names(codes: Iterable[str]) -> List[str]:
    from ckanext.rewi_schemas.dcat import derive
    names = []
    for code in codes:
        found = derive.state(code)
        name = found.name if found is not None else code
        if name and name not in names:
            names.append(name)
    return names


def build_metadata(pkg: Dict[str, Any], record_type: str,
                   settings: Settings, publication_year: int,
                   org_title: str = '',
                   project: Optional[Dict[str, Any]] = None,
                   project_url: str = '',
                   related_dois: Iterable[str] = ()) -> Dict[str, Any]:
    """DataCite JSON attributes for ``pkg`` (an anonymous package_show).

    ``project`` is the dataset's (or paper's first) research project, as an
    anonymous visitor sees it; ``related_dois`` are DOIs of records the
    paper cites (its datasets), used as ``References``.
    """
    general, specific = RESOURCE_TYPES[record_type]
    publisher: Dict[str, Any] = {'name': settings.publisher}
    if settings.publisher_ror:
        publisher.update(
            publisherIdentifier=settings.publisher_ror,
            publisherIdentifierScheme='ROR',
            schemeUri='https://ror.org/')
    attrs: Dict[str, Any] = {
        'creators': creators(pkg, org_title),
        'titles': [{'title': _text(pkg.get('title'))}]
        if _text(pkg.get('title')) else [],
        'publisher': publisher,
        'publicationYear': int(publication_year),
        'types': {'resourceTypeGeneral': general, 'resourceType': specific},
        'schemaVersion': SCHEMA_VERSION,
        'language': 'en',
    }
    notes = _text(pkg.get('notes'))
    if notes:
        attrs['descriptions'] = [{'description': notes,
                                  'descriptionType': 'Abstract'}]
    subjects = []
    for taxon in _list(pkg.get('rewi_taxa')):
        subjects.append({'subject': taxon})
    for tag in pkg.get('tags') or []:
        name = _text(tag.get('name') if isinstance(tag, dict) else tag)
        if name and {'subject': name} not in subjects:
            subjects.append({'subject': name})
    if subjects:
        attrs['subjects'] = subjects
    start, end = _text(pkg.get('temporal_start')), _text(
        pkg.get('temporal_end'))
    if start or end:
        attrs['dates'] = [{'date': '{}/{}'.format(start, end)
                           if start and end else (start or end),
                           'dateType': 'Collected'}]
    places = _state_names(_list(pkg.get('rewi_states')))
    if places:
        attrs['geoLocations'] = [{'geoLocationPlace': '{}, United States'
                                  .format(name)} for name in places]
    license_id = _text(pkg.get('license_id'))
    if license_id:
        rights = {'rights': _text(pkg.get('license_title')) or license_id}
        if license_id in LICENSE_URIS:
            rights['rightsUri'] = LICENSE_URIS[license_id]
        attrs['rightsList'] = [rights]
    version = _text(pkg.get('version'))
    if version:
        attrs['version'] = version
    related = []
    if project_url:
        related.append({'relatedIdentifier': project_url,
                        'relatedIdentifierType': 'URL',
                        'relationType': 'IsPartOf'})
    for doi in related_dois:
        related.append({'relatedIdentifier': doi,
                        'relatedIdentifierType': 'DOI',
                        'relationType': 'References'})
    if related:
        attrs['relatedIdentifiers'] = related
    funders = _list((project or {}).get('funding_organizations'))
    if funders:
        attrs['fundingReferences'] = [{'funderName': name}
                                      for name in funders]
    return attrs


def missing_properties(attrs: Dict[str, Any]) -> List[str]:
    """Mandatory DataCite properties that are absent or empty."""
    missing = []
    for name in MANDATORY:
        value = attrs.get(name)
        if name == 'publisher':
            value = (value or {}).get('name')
        if not value:
            missing.append(name)
    return missing


def metadata_hash(attrs: Dict[str, Any], url: str) -> str:
    """Stable fingerprint of what was sent, to skip no-op updates."""
    payload = json.dumps({'attributes': attrs, 'url': url}, sort_keys=True,
                         default=str)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


# -- the REST API ---------------------------------------------------------------

Request = Callable[..., Any]


class Client(object):
    """DataCite REST API calls. ``request`` defaults to
    ``requests.request``; tests pass a fake."""

    def __init__(self, settings: Settings,
                 request: Optional[Request] = None):
        self.settings = settings
        if request is None:
            import requests
            request = requests.request
        self._request = request

    def _call(self, method: str, path: str,
              body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        problems = self.settings.problems()
        if problems:
            raise DataCiteError('DOI minting is not configured: ' +
                                '; '.join(problems))
        url = self.settings.api_url + path
        try:
            response = self._request(
                method, url, json=body,
                auth=(self.settings.repository_id, self.settings.password),
                headers={'Content-Type': JSON_API, 'Accept': JSON_API},
                timeout=self.settings.timeout)
        except Exception as exc:  # ConnectionError, Timeout, ...
            raise DataCiteError('DataCite could not be reached ({})'.format(
                exc.__class__.__name__)) from None
        status = getattr(response, 'status_code', 0)
        if status == 204:
            return {}
        try:
            data = response.json()
        except ValueError:
            data = {}
        if status >= 400:
            raise DataCiteError('DataCite answered {}: {}'.format(
                status, _errors(data) or 'no details'))
        return data or {}

    def create_draft(self, attrs: Dict[str, Any]) -> str:
        """Create a draft DOI (random suffix); returns the DOI."""
        body = {'data': {'type': 'dois', 'attributes': dict(
            attrs, prefix=self.settings.prefix)}}
        data = self._call('POST', '/dois', body)
        doi = ((data.get('data') or {}).get('attributes') or {}).get(
            'doi') or (data.get('data') or {}).get('id')
        if not doi:
            raise DataCiteError('DataCite created no DOI')
        return str(doi).lower()

    def update(self, doi: str, attrs: Dict[str, Any], url: str,
               event: Optional[str] = None) -> Dict[str, Any]:
        attributes = dict(attrs, url=url)
        if event:
            attributes['event'] = event
        body = {'data': {'type': 'dois', 'attributes': attributes}}
        return self._call('PUT', '/dois/' + quote(doi, safe='/'), body)

    def publish(self, doi: str, attrs: Dict[str, Any], url: str):
        return self.update(doi, attrs, url, event='publish')

    def hide(self, doi: str):
        body = {'data': {'type': 'dois', 'attributes': {'event': 'hide'}}}
        return self._call('PUT', '/dois/' + quote(doi, safe='/'), body)

    def delete_draft(self, doi: str) -> None:
        self._call('DELETE', '/dois/' + quote(doi, safe='/'))


def _errors(data: Any) -> str:
    errors = (data or {}).get('errors') if isinstance(data, dict) else None
    parts = []
    for error in errors or []:
        if isinstance(error, dict):
            text = error.get('title') or error.get('detail') or ''
            source = error.get('source')
            parts.append('{}{}'.format(
                '{}: '.format(source) if isinstance(source, str) else '',
                text))
    return '; '.join(p for p in parts if p)
