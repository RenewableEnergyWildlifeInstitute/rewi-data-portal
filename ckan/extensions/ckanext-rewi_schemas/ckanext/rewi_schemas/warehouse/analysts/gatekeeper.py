# encoding: utf-8
"""Outside analysts' Warehouse logins, through the gatekeeper functions
(architecture.md 1.4, 6.7; deploy/postgres/initdb/lib/gatekeeper.psql).

CKAN-free, so the Warehouse tests use it against PostGIS alone.

- :func:`scram_verifier` turns a password into the SCRAM-SHA-256 verifier
  PostgreSQL stores. The web process computes it the moment the analyst
  submits the password; only the verifier is kept (and only until the
  evidence worker has created the login), never the password.
- :func:`create_login`, :func:`set_password`, :func:`drop_login` and
  :func:`list_logins` call ``gatekeeper.wha_*`` as ``wh_provisioner``, whose
  URL only ckan-worker-evidence and ckan-cron receive
  (``CKAN_REWI_WH_PROVISIONER_URL``, read from the environment because all
  CKAN containers share one ckan.ini).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import string
from typing import Any, Dict, List, Optional

import sqlalchemy as sa

#: Environment variable with the wh_provisioner URL (not a ckan.ini key).
PROVISIONER_ENV = 'CKAN_REWI_WH_PROVISIONER_URL'
#: The same rule as gatekeeper.check_name().
LOGIN_RE = re.compile(r'^wha_[a-z][a-z0-9_]{0,39}$')
PREFIX = 'wha_'
#: PostgreSQL's default iteration count (scram_iterations).
SCRAM_ITERATIONS = 4096
MIN_PASSWORD = 14
MAX_PASSWORD = 128
#: Printable ASCII: PostgreSQL applies SASLprep to passwords, which leaves
#: these unchanged, so the verifier computed here always matches what psql
#: and DBeaver send.
PASSWORD_CHARS = frozenset(string.ascii_letters + string.digits +
                           string.punctuation + ' ')


class GatekeeperNotConfigured(RuntimeError):
    """This process has no wh_provisioner URL (e.g. the web process)."""


def provisioner_url() -> str:
    return (os.environ.get(PROVISIONER_ENV) or '').strip()


def is_configured() -> bool:
    return bool(provisioner_url())


_engines: Dict[str, sa.engine.Engine] = {}


def engine(url: Optional[str] = None) -> sa.engine.Engine:
    url = url or provisioner_url()
    if not url:
        raise GatekeeperNotConfigured(
            '{} is not set (only ckan-worker-evidence and ckan-cron hold '
            'it)'.format(PROVISIONER_ENV))
    found = _engines.get(url)
    if found is None:
        found = sa.create_engine(
            url, poolclass=sa.pool.NullPool,
            connect_args={'application_name': 'rewi-gatekeeper'})
        _engines[url] = found
    return found


# -- names and passwords ----------------------------------------------------------

def login_name_for(username: str) -> str:
    """``wha_`` + the portal user name, lower-cased, with anything outside
    ``[a-z0-9_]`` replaced by ``_``, starting with a letter, at most 44
    characters (the gatekeeper's rule)."""
    base = re.sub(r'[^a-z0-9_]', '_', (username or '').lower())
    base = re.sub(r'_+', '_', base).strip('_')
    if not base or not base[0].isalpha():
        base = 'u' + base
    name = PREFIX + base[:40]
    return name.rstrip('_') if len(name) > len(PREFIX) + 1 else name


def valid_login_name(name: str) -> bool:
    return bool(name) and bool(LOGIN_RE.match(name))


def password_problem(password: str) -> Optional[str]:
    """Why a password cannot be used, or None."""
    if not password or len(password) < MIN_PASSWORD:
        return 'Use at least {} characters.'.format(MIN_PASSWORD)
    if len(password) > MAX_PASSWORD:
        return 'Use at most {} characters.'.format(MAX_PASSWORD)
    if not set(password) <= PASSWORD_CHARS:
        return ('Use only letters, digits, spaces and the punctuation of a '
                'standard keyboard (no accented letters or symbols).')
    if len(set(password)) < 5:
        return 'Use a less repetitive password.'
    return None


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode('ascii')


def scram_verifier(password: str, salt: Optional[bytes] = None,
                   iterations: int = SCRAM_ITERATIONS) -> str:
    """The SCRAM-SHA-256 verifier of ``password`` (RFC 5802/7677), in
    PostgreSQL's format ``SCRAM-SHA-256$<iter>:<salt>$<StoredKey>:<ServerKey>``.
    """
    problem = password_problem(password)
    if problem:
        raise ValueError(problem)
    salt = salt or secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt,
                                 iterations)
    client_key = hmac.new(salted, b'Client Key', hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b'Server Key', hashlib.sha256).digest()
    return 'SCRAM-SHA-256${}:{}${}:{}'.format(
        iterations, _b64(salt), _b64(stored_key), _b64(server_key))


# -- the gatekeeper functions -----------------------------------------------------

def _scope_json(scope: Dict[str, Any]) -> str:
    return json.dumps(scope or {}, sort_keys=True)


def create_login(eng: sa.engine.Engine, name: str, verifier: str,
                 valid_until, scope: Dict[str, Any], grant_id: str) -> None:
    with eng.begin() as conn:
        conn.execute(sa.text(
            'SELECT gatekeeper.wha_create(:n, :v, :u, CAST(:s AS jsonb), :g)'),
            {'n': name, 'v': verifier, 'u': valid_until,
             's': _scope_json(scope), 'g': grant_id})


def set_password(eng: sa.engine.Engine, name: str, verifier: str,
                 valid_until) -> None:
    with eng.begin() as conn:
        conn.execute(sa.text(
            'SELECT gatekeeper.wha_set_password(:n, :v, :u)'),
            {'n': name, 'v': verifier, 'u': valid_until})


def drop_login(eng: sa.engine.Engine, name: str) -> str:
    """'dropped', or 'absent' when there was no such login."""
    with eng.begin() as conn:
        return conn.execute(sa.text('SELECT gatekeeper.wha_drop(:n)'),
                            {'n': name}).scalar()


def list_logins(eng: sa.engine.Engine) -> List[Dict[str, Any]]:
    with eng.connect() as conn:
        return [dict(r) for r in conn.execute(sa.text(
            'SELECT role_name, valid_until, connection_limit, sessions '
            'FROM gatekeeper.wha_list()')).mappings()]


def short_error(exc: BaseException) -> str:
    """The first line of a database error, without parameters (never a
    verifier)."""
    orig = getattr(exc, 'orig', None) or exc
    text = str(getattr(orig, 'pgerror', None) or orig).strip()
    return (text.splitlines() or ['error'])[0][:300]
