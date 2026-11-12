#!/usr/bin/env python3
"""Generate apps/generated/apps.caddy from apps/registry.yaml.

Usage:
    python3 apps/tools/gen_caddy.py            # (re)write apps/generated/apps.caddy
    python3 apps/tools/gen_caddy.py --check    # exit 1 if it is out of date (CI)
    python3 apps/tools/gen_caddy.py --registry X --output Y

deploy/caddy/Caddyfile imports the output inside the site block
(``import /etc/caddy/apps.caddy``). For each enabled app it emits:

* a 308 from ``/apps/<slug>`` to ``/apps/<slug>/`` (Shiny needs the slash to
  resolve its relative asset URLs);
* ``handle_path /apps/<slug>/*`` -- which strips the prefix, so every app serves
  from "/" -- containing, in a literal ``route`` so the order is exactly as
  written rather than Caddy's default directive order:
    1. delete any client-sent ``X-Rewi-*`` header (defence in depth; the site
       block does this too). Inside ``route`` this runs *before*
       forward_auth; at the top level of handle_path Caddy would order
       request_header *after* forward_auth and delete the copied identity;
    2. the healthcheck path, proxied without auth, for uptime monitoring;
    3. for non-public apps, ``forward_auth ckan:5000`` against
       ``/rewi/app-auth/<slug>``, copying the three identity headers, with a
       401 turned into a redirect to the CKAN login page;
    4. ``reverse_proxy <upstream>``. Caddy proxies WebSocket upgrades
       natively; ``flush_interval -1`` and ``stream_close_delay`` keep Shiny's
       long-lived socket responsive and alive across Caddy config reloads.

The output is a pure function of the registry: apps sorted by slug, no
timestamps. Validation is the same JSON Schema the CKAN plugin uses
(ckanext/rewi_schemas/apps/registry.schema.json), loaded by file path so
this script runs without CKAN installed (it needs PyYAML and jsonschema).
"""
import argparse
import difflib
import importlib.util
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
DEFAULT_REGISTRY = os.path.join(REPO_ROOT, 'apps', 'registry.yaml')
DEFAULT_OUTPUT = os.path.join(REPO_ROOT, 'apps', 'generated', 'apps.caddy')
REGISTRY_MODULE = os.path.join(
    REPO_ROOT, 'ckan', 'extensions', 'ckanext-rewi_schemas', 'ckanext',
    'rewi_schemas', 'apps', 'registry.py')

#: Where Caddy reaches CKAN for forward_auth (compose service name and port).
CKAN_UPSTREAM = 'ckan:5000'
IDENTITY_HEADERS = ('X-Rewi-User-Id', 'X-Rewi-User-Name', 'X-Rewi-Sysadmin')

#: The portal's own origin, resolved by Caddy from the same PORTAL_DOMAIN
#: environment variable as the Caddyfile's site address (HTTPS, port 443).
PORTAL_ORIGIN = 'https://{$PORTAL_DOMAIN:localhost}'

#: Handshake headers kept off the forward_auth subrequest (see render_app).
WEBSOCKET_HEADERS = ('Connection', 'Upgrade', 'Sec-WebSocket-Key',
                     'Sec-WebSocket-Version', 'Sec-WebSocket-Extensions',
                     'Sec-WebSocket-Protocol')

#: How long Caddy keeps an open WebSocket alive after a config reload before
#: closing it. Shiny sessions lose their state when the socket drops, so a
#: proxy reload should not kick every user out mid-analysis.
STREAM_CLOSE_DELAY = '5m'

HEADER = """\
# GENERATED FILE -- DO NOT EDIT.
# Source: apps/registry.yaml. Regenerate with: python3 apps/tools/gen_caddy.py
# Imported inside the site block of deploy/caddy/Caddyfile.
"""

INDENT = '\t'


def load_registry_module():
    """Import registry.py by path, avoiding the ckanext namespace package."""
    spec = importlib.util.spec_from_file_location(
        'rewi_apps_registry', REGISTRY_MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _block(lines, depth):
    return [INDENT * depth + line if line else '' for line in lines]


def render_app(app):
    """The Caddyfile lines for one registry entry.

    Every interpolated value (slug, upstream, healthcheck) has already been
    constrained by the registry schema to characters that cannot break out of
    a Caddyfile token, so plain string formatting is safe here.
    """
    slug = app['slug']
    prefix = '/apps/{}'.format(slug)
    upstream = app['upstream']
    public = app['audience'] == 'public'

    route = [
        '# Never trust identity headers from the client.',
        'request_header -X-Rewi-*',
        '',
        '# Unauthenticated healthcheck for uptime monitoring.',
        '@health path {}'.format(app['healthcheck']),
        'reverse_proxy @health {}'.format(upstream),
        '',
        # Cross-site WebSocket hijacking: browsers attach cookies to a
        # handshake started by any page, and the handshake is not subject to
        # CORS. Only the portal's own pages may open an app socket; browsers
        # always send Origin on a handshake, so a missing one is refused too.
        '# Only the portal itself may open an app WebSocket.',
        '@foreign_ws {',
        INDENT + 'header_regexp Upgrade (?i)^websocket$',
        INDENT + 'not header Origin {}'.format(PORTAL_ORIGIN),
        '}',
        'respond @foreign_ws 403',
        '',
    ]
    if public:
        route += ['# audience: public -- no forward_auth.', '']
    else:
        route += [
            '# audience: {} -- enforced by CKAN.'.format(app['audience']),
            'forward_auth {} {{'.format(CKAN_UPSTREAM),
        ]
        route += _block([
            'uri /rewi/app-auth/{}'.format(slug),
            'copy_headers {}'.format(' '.join(IDENTITY_HEADERS)),
            # The auth subrequest copies the client's headers, so Shiny's
            # WebSocket handshake would reach CKAN as an upgrade request, and
            # CKAN answers that with a 400, which kills the socket and leaves
            # every server-rendered output (the map included) blank.
            # Strip the upgrade headers here only; the real reverse_proxy
            # below still receives them.
        ] + [
            'header_up -{}'.format(h) for h in WEBSOCKET_HEADERS
        ] + [
            '@unauth status 401',
            'handle_response @unauth {',
            INDENT + 'redir * /user/login?came_from={}/ 302'.format(prefix),
            '}',
        ], 1)
        route += ['}', '']
    route += ['reverse_proxy {} {{'.format(upstream)]
    route += _block([
        'flush_interval -1',
        'stream_close_delay {}'.format(STREAM_CLOSE_DELAY),
        'header_up X-Forwarded-Prefix {}'.format(prefix),
    ], 1)
    route += ['}']

    lines = [
        '# {} ({})'.format(slug, app['title'].replace('\n', ' ')),
        'redir {} {}/ 308'.format(prefix, prefix),
        'handle_path {}/* {{'.format(prefix),
    ]
    lines += _block(['route {'] + _block(route, 1) + ['}'], 1)
    lines += ['}']
    return lines


def render(apps):
    """The whole apps.caddy text for a list of validated registry entries."""
    lines = HEADER.splitlines()
    enabled = sorted((a for a in apps if a.get('enabled', True)),
                     key=lambda a: a['slug'])
    disabled = sorted(a['slug'] for a in apps if not a.get('enabled', True))
    if disabled:
        lines += ['# Disabled (enabled: false): {}'.format(', '.join(disabled))]
    if not enabled:
        lines += ['# No enabled apps.']
    for app in enabled:
        lines += [''] + render_app(app)
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--registry', default=DEFAULT_REGISTRY)
    parser.add_argument('--output', default=DEFAULT_OUTPUT)
    parser.add_argument('--check', action='store_true',
                        help='do not write; exit 1 if the output is stale')
    args = parser.parse_args(argv)

    registry = load_registry_module()
    try:
        apps = registry.load_strict(args.registry)
    except registry.RegistryError as exc:
        sys.stderr.write('{} is invalid:\n'.format(args.registry))
        for error in exc.errors:
            sys.stderr.write('  - {}\n'.format(error))
        return 2

    text = render(apps)

    if args.check:
        try:
            with open(args.output) as current_file:
                current = current_file.read()
        except IOError:
            current = ''
        if current != text:
            sys.stderr.write(
                '{} is out of date; run python3 apps/tools/gen_caddy.py\n'
                .format(os.path.relpath(args.output, REPO_ROOT)))
            sys.stderr.writelines(difflib.unified_diff(
                current.splitlines(True), text.splitlines(True),
                'current', 'expected'))
            return 1
        return 0

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w') as output_file:
        output_file.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
