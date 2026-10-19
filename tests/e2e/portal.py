"""HTTP client for the end-to-end suite: one authenticated session per demo
user against a running portal.

How users authenticate, in order:

1. ``REWI_E2E_TOKENS``: a JSON file (or inline JSON) ``{user: api_token}``
   from ``ckan rewi-seed tokens``. Preferred: it works with reCAPTCHA on
   and never touches the login form.
2. The login form with ``REWI_SEED_PASSWORD_<USER>`` or
   ``REWI_SEED_PASSWORD`` (what ``make seed`` used), then an API token
   created through the session (CSRF header from the page's meta tags).

An API token in the ``Authorization`` header identifies the user on every
CKAN route, not just ``/api`` (CKAN 2.10+), and exempts the request from
CSRF, so pages, downloads and actions all use the same session.
"""
import importlib.util
import json
import os
import re
import sys
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import urljoin

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
EXT = os.path.join(REPO, 'ckan', 'extensions', 'ckanext-rewi_schemas',
                   'ckanext', 'rewi_schemas')
SEED_DIR = os.path.join(EXT, 'seed')
FIXTURES_DIR = os.path.join(REPO, 'tests', 'fixtures')

ANONYMOUS = 'anonymous'
TIMEOUT = float(os.environ.get('REWI_E2E_HTTP_TIMEOUT', '60'))


def _load(name: str, path: str):
    """Load a module by file path: seed/plan.py and seed/files.py import
    nothing from CKAN, so the suite reads them without installing CKAN."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PLAN = _load('rewi_seed_plan', os.path.join(SEED_DIR, 'plan.py'))
FILES = _load('rewi_seed_files', os.path.join(SEED_DIR, 'files.py'))


def base_url() -> Optional[str]:
    """``PORTAL_URL`` (the spec's name) or ``REWI_E2E_BASE_URL`` (what
    ``make e2e`` passes)."""
    url = os.environ.get('PORTAL_URL') or os.environ.get('REWI_E2E_BASE_URL')
    return url.rstrip('/') if url else None


def tls_verify():
    """``REWI_E2E_VERIFY_TLS=false`` for the dev stack's internal CA, or a
    CA bundle path; default: verify against the system store."""
    value = os.environ.get('REWI_E2E_VERIFY_TLS', 'true')
    if value.lower() in ('0', 'false', 'no'):
        return False
    if value.lower() in ('1', 'true', 'yes'):
        return True
    return value


class ActionError(AssertionError):
    def __init__(self, name: str, status: int, error: Any):
        super().__init__('{} -> HTTP {}: {}'.format(name, status, error))
        self.status = status
        self.error = error


CSRF_FIELD = re.compile(
    r'<meta name="csrf_field_name" content="([^"]+)"\s*/?>')


def csrf_from(html: str):
    """``(field name, token)`` from CKAN's base template meta tags."""
    field = CSRF_FIELD.search(html)
    name = field.group(1) if field else '_csrf_token'
    token = re.search(r'<meta name="{}" content="([^"]+)"\s*/?>'.format(
        re.escape(name)), html)
    return name, token.group(1) if token else None


def load_tokens() -> Dict[str, str]:
    raw = os.environ.get('REWI_E2E_TOKENS')
    if not raw:
        return {}
    if os.path.exists(raw):
        with open(raw, encoding='utf-8') as handle:
            raw = handle.read()
    tokens = json.loads(raw)
    if not isinstance(tokens, dict):
        raise ValueError('REWI_E2E_TOKENS must be a JSON object')
    return tokens


def password_for(user: str) -> Optional[str]:
    return (os.environ.get('REWI_SEED_PASSWORD_{}'.format(user.upper()))
            or os.environ.get('REWI_SEED_PASSWORD'))


class Portal(object):
    """Sessions per user plus small helpers for actions and pages."""

    def __init__(self, url: str, verify=True,
                 tokens: Optional[Dict[str, str]] = None):
        self.url = url.rstrip('/')
        self.verify = verify
        self.tokens = dict(tokens or {})
        self._sessions: Dict[str, requests.Session] = {}
        self._user_ids: Dict[str, str] = {}

    # -- sessions -------------------------------------------------------------

    def abs(self, path: str) -> str:
        return path if path.startswith('http') else urljoin(
            self.url + '/', path.lstrip('/'))

    def _new_session(self) -> requests.Session:
        session = requests.Session()
        session.verify = self.verify
        session.headers['User-Agent'] = 'rewi-e2e'
        return session

    def session(self, user: str) -> requests.Session:
        if user not in self._sessions:
            session = self._new_session()
            if user != ANONYMOUS:
                session.headers['Authorization'] = self.token(user)
            self._sessions[user] = session
        return self._sessions[user]

    def token(self, user: str) -> str:
        if user not in self.tokens:
            self.tokens[user] = self._token_via_login(user)
        return self.tokens[user]

    def add_token(self, user: str, token: str) -> None:
        self.tokens[user] = token
        self._sessions.pop(user, None)

    def _token_via_login(self, user: str) -> str:
        password = password_for(user)
        if not password:
            raise RuntimeError(
                'No credentials for {}: set REWI_E2E_TOKENS (output of '
                '`ckan rewi-seed tokens`) or REWI_SEED_PASSWORD'.format(user))
        browser = _CookieSession(self._new_session())
        page = browser.request('get', self.abs('/user/login'))
        field, csrf = csrf_from(page.text)
        response = browser.request(
            'post', self.abs('/user/login'),
            data={'login': user, 'password': password, field: csrf or ''})
        location = response.headers.get('Location', '')
        if response.status_code not in (302, 303) or '/user/login' in \
                location:
            raise RuntimeError(
                'Login as {} failed (HTTP {}). With reCAPTCHA enabled use '
                'REWI_E2E_TOKENS instead.'.format(user, response.status_code))
        _, csrf = csrf_from(browser.request(
            'get', self.abs('/dashboard/datasets')).text)
        created = browser.request(
            'post', self.abs('/api/3/action/api_token_create'),
            json={'user': user, 'name': 'rewi-e2e-login'},
            headers={'X-CSRFToken': csrf or ''})
        body = created.json()
        if not body.get('success'):
            raise RuntimeError('api_token_create for {}: {}'.format(
                user, body.get('error')))
        return body['result']['token']

    # -- HTTP ------------------------------------------------------------------

    def get(self, user: str, path: str, **kwargs) -> requests.Response:
        kwargs.setdefault('allow_redirects', False)
        kwargs.setdefault('timeout', TIMEOUT)
        return self.session(user).get(self.abs(path), **kwargs)

    def post(self, user: str, path: str, **kwargs) -> requests.Response:
        kwargs.setdefault('allow_redirects', False)
        kwargs.setdefault('timeout', TIMEOUT)
        return self.session(user).post(self.abs(path), **kwargs)

    def action(self, user: str, name: str, data: Optional[Dict] = None,
               files: Optional[Dict] = None, get: bool = False
               ) -> requests.Response:
        """The raw response of ``/api/3/action/<name>``."""
        path = '/api/3/action/{}'.format(name)
        if get:
            return self.get(user, path, params=data or {})
        if files:
            form = {k: v if isinstance(v, str) else json.dumps(v)
                    for k, v in (data or {}).items()}
            return self.post(user, path, data=form, files=files)
        return self.post(user, path, json=data or {})

    def call(self, user: str, name: str, data: Optional[Dict] = None,
             files: Optional[Dict] = None, get: bool = False) -> Any:
        """The action's result; :class:`ActionError` on any failure."""
        response = self.action(user, name, data, files, get)
        try:
            body = response.json()
        except ValueError:
            raise ActionError(name, response.status_code,
                              response.text[:300]) from None
        if response.status_code != 200 or not body.get('success'):
            raise ActionError(name, response.status_code, body.get('error'))
        return body['result']

    def user_id(self, user: str) -> str:
        if user not in self._user_ids:
            self._user_ids[user] = self.call(
                PLAN.SYSADMIN, 'user_show', {'id': user}, get=True)['id']
        return self._user_ids[user]

    def reachable(self) -> Optional[str]:
        """None when the portal answers status_show, else why not."""
        try:
            response = self.get(ANONYMOUS, '/api/3/action/status_show')
        except requests.RequestException as exc:
            return str(exc)
        if response.status_code != 200:
            return 'status_show answered HTTP {}'.format(response.status_code)
        return None


class _CookieSession(object):
    """Carries CKAN's session cookie by hand.

    CKAN sends ``Domain=`` (empty) when SESSION_COOKIE_DOMAIN is unset.
    Browsers ignore an empty Domain attribute (RFC 6265 5.2.3), but Python's
    cookie jar stores it and then never sends the cookie back, so the
    cookie is taken from each Set-Cookie header instead."""

    def __init__(self, session: requests.Session, name: str = 'ckan'):
        self.session = session
        self.name = name
        self.value: Optional[str] = None

    def request(self, method: str, url: str, **kwargs) -> requests.Response:
        headers = dict(kwargs.pop('headers', None) or {})
        if self.value:
            headers['Cookie'] = '{}={}'.format(self.name, self.value)
        self.session.cookies.clear()
        response = self.session.request(method, url, headers=headers,
                                        allow_redirects=False,
                                        timeout=TIMEOUT, **kwargs)
        match = re.search(r'(?:^|[\s,]){}=([^;]+)'.format(
            re.escape(self.name)), response.headers.get('Set-Cookie', ''))
        if match:
            self.value = match.group(1)
        return response


def wait_for(check: Callable[[], Any], timeout: float, interval: float = 5,
             what: str = 'condition') -> Any:
    """Poll ``check`` until it returns something truthy (returned), or fail
    after ``timeout`` seconds with the last value."""
    deadline = time.monotonic() + timeout
    last = None
    while True:
        last = check()
        if last:
            return last
        if time.monotonic() > deadline:
            raise AssertionError('Timed out after {:.0f}s waiting for {} '
                                 '(last: {!r})'.format(timeout, what, last))
        time.sleep(interval)


def async_timeout() -> float:
    """Seconds to wait for worker jobs (validation, promotion, marts)."""
    return float(os.environ.get('REWI_E2E_ASYNC_TIMEOUT', '600'))


def is_login_redirect(response: requests.Response) -> bool:
    location = response.headers.get('Location', '')
    return response.status_code in (302, 303, 307) and \
        '/user/login' in location and 'came_from' in location
