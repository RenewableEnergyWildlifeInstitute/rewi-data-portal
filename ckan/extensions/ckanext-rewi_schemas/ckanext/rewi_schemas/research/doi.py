# encoding: utf-8
"""DOI and ORCID normalisation (plain Python, no CKAN imports).

DOIs are case-insensitive by definition (DOI Handbook 2.4), and people paste
them in many shapes: ``doi:10.1/X``, ``https://doi.org/10.1/X``,
``http://dx.doi.org/10.1/X``. Storing one canonical form (lower case, no
resolver prefix) is what makes the uniqueness check and the DCAT
``adms:identifier`` crosswalk reliable.
"""
import re
from typing import Optional

#: Resolver prefixes stripped before storage, longest first so
#: ``https://dx.doi.org/`` is not left as ``dx.doi.org/...``.
_DOI_PREFIXES = (
    'https://dx.doi.org/',
    'http://dx.doi.org/',
    'https://doi.org/',
    'http://doi.org/',
    'dx.doi.org/',
    'doi.org/',
    'doi:',
)

#: Crossref's recommended pattern for modern DOIs (10.<registrant>/<suffix>),
#: relaxed to any non-space suffix: older DOIs contain <, >, ; and #.
DOI_RE = re.compile(r'^10\.\d{4,9}/\S+$')

ORCID_RE = re.compile(r'^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$')
_ORCID_PREFIXES = ('https://orcid.org/', 'http://orcid.org/', 'orcid.org/')


class InvalidIdentifier(ValueError):
    """Raised for a value that cannot be a DOI or ORCID iD."""


def normalize_doi(value: Optional[str]) -> str:
    """Canonical DOI: trimmed, resolver prefix removed, lower case.

    Returns '' for a blank value and raises InvalidIdentifier when the
    result does not look like a DOI.
    """
    text = (value or '').strip()
    if not text:
        return ''
    lowered = text.lower()
    for prefix in _DOI_PREFIXES:
        if lowered.startswith(prefix):
            lowered = lowered[len(prefix):]
            break
    lowered = lowered.strip()
    if not DOI_RE.match(lowered):
        raise InvalidIdentifier(
            'Not a DOI: {}. A DOI looks like 10.1002/jwmg.22001.'.format(text))
    return lowered


def doi_url(doi: Optional[str]) -> str:
    """https://doi.org/ link for a stored DOI, or ''."""
    return 'https://doi.org/{}'.format(doi) if doi else ''


def _orcid_checksum_ok(digits: str) -> bool:
    """ISO 7064 MOD 11-2 check digit, as specified by ORCID."""
    total = 0
    for char in digits[:-1]:
        total = (total + int(char)) * 2
    remainder = total % 11
    result = (12 - remainder) % 11
    expected = 'X' if result == 10 else str(result)
    return digits[-1] == expected


def normalize_orcid(value: Optional[str]) -> str:
    """Bare ORCID iD (``0000-0002-1825-0097``) or ''.

    Accepts the URL form and missing hyphens; rejects a wrong check digit,
    which catches most typos before they end up in DCAT output.
    """
    text = (value or '').strip()
    if not text:
        return ''
    lowered = text.lower()
    for prefix in _ORCID_PREFIXES:
        if lowered.startswith(prefix):
            text = text[len(prefix):]
            break
    digits = text.replace('-', '').replace(' ', '').upper()
    if len(digits) != 16 or not re.match(r'^\d{15}[\dX]$', digits):
        raise InvalidIdentifier(
            'Not an ORCID iD: {}. It looks like 0000-0002-1825-0097.'.format(
                value))
    if not _orcid_checksum_ok(digits):
        raise InvalidIdentifier(
            'The ORCID iD {} has a wrong check digit.'.format(value))
    return '-'.join(digits[i:i + 4] for i in range(0, 16, 4))
