# encoding: utf-8
"""Percent-encode the paging URIs of ``/catalog.<format>``.

ckanext-dcat 2.4.4 builds the catalog's hydra paging URIs (first, last,
next, previous, and the current page as the collection's subject) in
``ckanext.dcat.logic._pagination_info`` by pasting the
*decoded* ``q`` / ``fq`` request arguments into the URL unencoded. A query
with a space, a quote or angle brackets -- ``fq=name:(a OR b)`` is enough --
then yields an invalid IRI, rdflib refuses to serialise it as Turtle, and
the endpoint answers HTTP 500 to everyone, anonymous visitors included.

``install()`` wraps that function once, at plugin load, so every paging URI
it returns is rebuilt with an encoded query string. The wrapper looks the
original up by module attribute because ``dcat_catalog_show`` and
``dcat_catalog_search`` call it through the module globals. Remove this
module when the pinned ckanext-dcat encodes the parameters itself (re-check
on every ckanext-dcat bump; ``tests/dcat/test_paging.py`` covers it).
"""
import functools
import logging
import re
from typing import Any, Dict, Iterable, Optional, Tuple
from urllib.parse import quote, urlencode

log = logging.getLogger(__name__)

#: The paging keys whose values are URIs ('current' becomes the subject of
#: the hydra:PagedCollection node, the others its objects).
URI_KEYS = ('current', 'first', 'last', 'next', 'previous')
#: The request arguments ckanext-dcat 2.4.4 carries into paging URIs, in its
#: order (``_pagination_info._page_url``).
CARRIED_ARGS = ('modified_since', 'profiles', 'q', 'fq')
_PAGE = re.compile(r'[?&]page=(\d+)$')
#: Everything RFC 3986 allows unencoded in a URI, plus '%' so existing
#: escapes survive; spaces, quotes, <>{}|\\^` and non-ASCII get encoded.
_SAFE = "-._~:/?#[]@!$&'()*+,;=%"
_MARKER = '_rewi_encoded'


def encode_uri(uri: str) -> str:
    """``uri`` with every character that is not valid in an IRI reference
    percent-encoded; an already valid URI is returned unchanged."""
    return quote(uri, safe=_SAFE)


def rebuild_uri(uri: str, args: Iterable[Tuple[str, str]]) -> str:
    """The paging ``uri`` dcat built, rebuilt from the request ``args`` with
    a properly encoded query string (so '+', '&' and '#' inside a value are
    escaped as well). Falls back to :func:`encode_uri` if ``uri`` does not
    have the shape dcat 2.4.4 produces (``<base>?...page=N``)."""
    match = _PAGE.search(uri)
    if not match:
        return encode_uri(uri)
    base = uri.split('?', 1)[0]
    params = [(k, v) for k, v in args
              if k in CARRIED_ARGS and k != 'page']
    params.append(('page', match.group(1)))
    return '{}?{}'.format(encode_uri(base), urlencode(params))


def _request_args() -> Optional[Iterable[Tuple[str, str]]]:
    """The current request's arguments as dcat reads them (first value per
    key), or None outside a request."""
    try:
        from ckan.plugins import toolkit
        return list(toolkit.request.args.items())
    except (RuntimeError, AttributeError, TypeError):
        return None


def encode_paging(info: Dict[str, Any],
                  args: Optional[Iterable[Tuple[str, str]]] = None
                  ) -> Dict[str, Any]:
    """Encode the URI values of a ``_pagination_info`` result in place."""
    if not isinstance(info, dict):
        return info
    if args is not None:
        args = list(args)
    for key in URI_KEYS:
        if isinstance(info.get(key), str):
            info[key] = (rebuild_uri(info[key], args) if args is not None
                         else encode_uri(info[key]))
    return info


def install() -> bool:
    """Wrap ``ckanext.dcat.logic._pagination_info``; idempotent.

    Returns False (and logs) if the pinned ckanext-dcat no longer has the
    function, so a dcat upgrade degrades to its own behaviour instead of
    breaking CKAN's start.
    """
    try:
        from ckanext.dcat import logic
    except ImportError:  # dcat not installed: nothing to fix
        return False
    original = getattr(logic, '_pagination_info', None)
    if original is None:
        log.warning('ckanext.dcat.logic._pagination_info is gone; catalog '
                    'paging URIs are no longer encoded by rewi_dcat')
        return False
    if getattr(original, _MARKER, False):
        return True

    @functools.wraps(original)
    def _pagination_info(query, data_dict):
        return encode_paging(original(query, data_dict), _request_args())

    setattr(_pagination_info, _MARKER, True)
    logic._pagination_info = _pagination_info
    return True
