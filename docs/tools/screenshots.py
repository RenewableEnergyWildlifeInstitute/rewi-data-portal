#!/usr/bin/env python3
"""Capture the annotated screenshots used in the documentation.

architecture.md section 14: screenshots are captured by Playwright against a
portal loaded with ``make seed``, and regenerated whenever the theme changes,
so the pictures in the user, admin, maintainer and developer guides show the
real interface. Each shot logs in as one of the demo users (component
testing's seed: ``ext/seed/plan.py``), opens a page, outlines the parts the
docs talk about with a REWI-orange CSS outline and a numbered tag, and writes
``docs/assets/screenshots/<name>.png``.

Usage::

    PORTAL_URL=https://localhost REWI_SEED_PASSWORD=... \\
        python docs/tools/screenshots.py [--only NAME ...] [--list]

``REWI_SEED_PASSWORD`` is the demo users' password from ``deploy/.env``
(``REWI_SEED_PASSWORD_<USER>`` overrides it for one user, as in the seed).
TLS errors are ignored for ``localhost`` (Caddy's internal CA), and
verified everywhere else unless ``--insecure`` is given.

An outline whose selector matches nothing is reported and skipped rather
than failing the run: templates change, and a slightly stale outline is
better than no screenshot. The run fails (exit 1) when a page cannot be
opened or a login fails, because then the picture would be wrong.
"""
import argparse
import dataclasses
import os
import sys
from collections.abc import Sequence
from urllib.parse import urljoin, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(os.path.dirname(HERE), 'assets', 'screenshots')

#: REWI accent (architecture.md 11): the outline must stand out on both the
#: white pages and the navy header.
OUTLINE_COLOR = '#dd7527'

#: Elements that are not part of the product and must never be captured
#: (the Flask debug toolbar of the dev stack, cookie banners).
HIDE_CSS = """
#flDebug, #flDebugToolbarHandle, .flDebug { display: none !important; }
.site-header .debug { display: none !important; }  /* ckan debug = true */
"""

HIDE_SCRIPT = """
document.addEventListener('DOMContentLoaded', () => {
  const style = document.createElement('style');
  style.textContent = """ + repr(HIDE_CSS) + """;
  document.head.appendChild(style);
});
"""

#: The seeded demo users (component testing, ext/seed/plan.py).
SEED_USERS = ('sysadmin_rewi', 'admin_alpha', 'manager_alpha', 'viewer_alpha',
              'admin_beta', 'manager_beta', 'outsider')


@dataclasses.dataclass(frozen=True)
class Shot:
    """One screenshot.

    ``outlines`` are ``(css selector, label)`` pairs; the label is drawn in a
    small tag at the element's top-left corner. ``clip`` limits the picture
    to one element (plus ``pad`` pixels); otherwise the viewport (or the full
    page with ``full_page``) is captured.
    """
    name: str
    path: str
    user: str | None = None
    outlines: tuple[tuple[str, str], ...] = ()
    wait_for: str | None = None
    clip: str | None = None
    full_page: bool = False
    viewport: tuple[int, int] = (1280, 900)
    settle_ms: int = 600
    timeout_ms: int = 30000
    pad: int = 16
    #: Interactions before capturing: ('click', selector) or ('shiny_idle', '').
    steps: tuple[tuple[str, str], ...] = ()
    docs: str = ''


#: Every screenshot the docs embed. Keep in step with the image links in
#: docs/**.md (the strict build fails on a missing image).
SHOTS: tuple[Shot, ...] = (
    Shot('home', '/', outlines=(
        ('[data-testid=home-search]', '1'), ('[data-testid=home-stats]', '2')),
        docs='user/index.md'),
    Shot('register', '/user/register', outlines=(('form', ''),),
         docs='user/getting-started.md'),
    Shot('search', '/search?q=camera', outlines=(
        ('[data-testid=search-tabs]', '1'),
        ('.secondary, aside', '2'),
        ('[data-testid=search-item] .rewi-badges', '3')),
        wait_for='[data-testid=search-results]', docs='user/search.md'),
    Shot('dataset-meta-only', '/dataset/demo-camtrap-meta-only',
         user='manager_beta', outlines=(
             ('[data-testid=access-notice], [data-testid=request-access]', '1'),
             ('.resource-list, #dataset-resources', '2')),
         docs='user/downloading.md'),
    Shot('request-access', '/dataset/demo-camtrap-meta-only/request-access',
         user='manager_beta',
         outlines=(('[data-testid=request-access-form]', ''),),
         docs='user/request-access.md'),
    Shot('project', '/project/demo-project-public', outlines=(
        ('[data-testid=project-datasets]', '1'),
        ('[data-testid=project-papers]', '2'),
        ('[data-testid=project-people]', '3'),
        ('[data-testid=project-facilities]', '4')), full_page=True,
        settle_ms=1500, docs='user/projects-and-papers.md'),
    Shot('dataset-new', '/dataset/new', user='manager_alpha', outlines=(
        ('#field-rewi_package_type', '1'),
        ('#field-research_project', '2'),
        ('#field-rewi_access_tier', '3')), full_page=True,
        docs='user/uploading.md'),
    # The study area preview on the edit form of a member's dataset: the
    # widget previews the stored exact area on load.
    Shot('study-area-org', '/dataset/edit/demo-camtrap-public',
         user='manager_alpha', clip='.rewi-study-area__preview',
         wait_for='.rewi-study-area__summary:not(:empty)', settle_ms=2500,
         pad=8, steps=(('click', '.rewi-study-area__map '
                                 '.leaflet-control-zoom-in'),) * 3,
         docs='user/uploading.md'),
    Shot('study-area-public', '/dataset/edit/demo-camtrap-public',
         user='manager_alpha', clip='.rewi-study-area__preview',
         wait_for='.rewi-study-area__summary:not(:empty)', settle_ms=2500,
         pad=8, steps=(('click', 'input[name=rewi-study-area-view]'
                                 '[value=public]'),),
         docs='user/uploading.md'),
    Shot('validation-report', '/dataset/demo-camtrap-public/package-validation',
         user='manager_alpha', outlines=(
             ('[data-testid=package-validation]', ''),),
         docs='user/uploading.md'),
    Shot('unvalidated-warning', '/dataset/demo-unvalidated-pdf',
         outlines=(('[data-testid=unvalidated-warning]', ''),),
         docs='user/uploading.md'),
    Shot('coverage', '/insights/coverage',
         outlines=(('[data-testid=coverage-map]', ''),),
         wait_for='[data-testid=coverage-map]', settle_ms=4000,
         docs='user/dashboards.md'),
    Shot('explore', '/insights/explore', user='viewer_alpha', outlines=(
        ('[data-testid=explore-map]', '1'), ('[data-testid=explore-states]', '2')),
        settle_ms=2500, full_page=True, docs='user/dashboards.md'),
    Shot('simulation', '/apps/solar-camtrap-sim/', user='viewer_alpha',
         wait_for='#capacity_mw', settle_ms=3000, timeout_ms=180000,
         steps=(('shiny_idle', ''), ('click', 'input[name=z_source][value=archetype]'),
                ('shiny_idle', ''), ('click', '#simulate'), ('shiny_idle', '')),
         viewport=(1440, 1000), docs='user/simulation.md'),
    Shot('org-dashboard', '/organization/alpha-energy/dashboard',
         user='admin_alpha', outlines=(
             ('[data-testid=panel-datasets]', '1'),
             ('[data-testid=panel-contribution]', '2'),
             ('[data-testid=panel-warehouse]', '3'),
             ('[data-testid=panel-requests]', '4'),
             ('[data-testid=panel-grants]', '5'),
             ('[data-testid=panel-downloads]', '6')),
         full_page=True, settle_ms=2000, docs='admin/org-dashboard.md'),
    Shot('org-dashboard-contribution', '/organization/alpha-energy/dashboard',
         user='admin_alpha', clip='[data-testid=panel-contribution]',
         outlines=(('[data-testid=not-contributed-list]', '1'),
                   ('[data-testid=embargo-list]', '2')),
         settle_ms=1500, docs='admin/org-dashboard.md'),
    Shot('facility-review', '/organization/alpha-energy/dashboard',
         user='admin_alpha', clip='[data-testid=panel-warehouse]',
         outlines=(('[data-testid=unresolved-facilities]', ''),),
         settle_ms=1500, docs='admin/facility-review.md'),
    Shot('members', '/organization/members/alpha-energy', user='admin_alpha',
         outlines=(('[data-testid=members-table]', ''),),
         docs='admin/roles.md'),
    Shot('membership-requests', '/organization/beta-wildlife/membership-requests',
         user='admin_beta', outlines=(('form', ''),),
         docs='admin/membership.md'),
    Shot('access-requests', '/organization/alpha-energy/access-requests',
         user='admin_alpha', outlines=(
             ('[data-testid=decide-form]', '1'), ('[data-testid=grants-table]', '2')),
         full_page=True, docs='admin/access-requests.md'),
    Shot('warehouse-admin', '/ckan-admin/warehouse', user='sysadmin_rewi',
         outlines=(('#rewi-facility-q', '1'), ('.rewi-warehouse-loads', '2')),
         docs='maintainer/warehouse.md'),
    Shot('apps', '/apps', user='viewer_alpha',
         outlines=(('[data-testid=rewi-app-card]', ''),),
         docs='developer/apps.md'),
)

ANNOTATE_JS = """
([selectors, color]) => {
  const missing = [];
  for (const [selector, label] of selectors) {
    const el = document.querySelector(selector);
    if (!el) { missing.push(selector); continue; }
    el.style.outline = `4px solid ${color}`;
    el.style.outlineOffset = '3px';
    if (!label) continue;
    const box = el.getBoundingClientRect();
    const tag = document.createElement('div');
    tag.textContent = label;
    tag.setAttribute('aria-hidden', 'true');
    Object.assign(tag.style, {
      position: 'absolute', zIndex: 2147483647,
      left: `${Math.max(0, box.left + window.scrollX - 14)}px`,
      top: `${Math.max(0, box.top + window.scrollY - 14)}px`,
      width: '28px', height: '28px', lineHeight: '28px',
      borderRadius: '50%', background: color, color: '#fff',
      font: '700 15px/28px Arial, sans-serif', textAlign: 'center',
      boxShadow: '0 1px 4px rgba(0,0,0,.35)',
    });
    document.body.appendChild(tag);
  }
  return missing;
}
"""


def password_for(user: str, env=os.environ) -> str | None:
    """The seed's rule: REWI_SEED_PASSWORD_<USER> wins over
    REWI_SEED_PASSWORD."""
    return env.get('REWI_SEED_PASSWORD_' + user.upper()) or \
        env.get('REWI_SEED_PASSWORD') or None


def select_shots(names: Sequence[str] | None) -> list[Shot]:
    if not names:
        return list(SHOTS)
    known = {shot.name: shot for shot in SHOTS}
    unknown = [n for n in names if n not in known]
    if unknown:
        raise SystemExit('unknown shot(s): {} (see --list)'.format(
            ', '.join(unknown)))
    return [known[n] for n in names]


#: Shiny marks <html> with .shiny-busy while the server computes.
SHINY_IDLE_JS = (
    "() => window.Shiny && Shiny.shinyapp && Shiny.shinyapp.isConnected() "
    "&& !document.documentElement.classList.contains('shiny-busy')")


def run_steps(page, steps: Sequence[tuple[str, str]]) -> None:
    for action, target in steps:
        if action == 'click':
            page.locator(target).first.click()
            page.wait_for_timeout(500)  # let Shiny register the input change
        elif action == 'shiny_idle':
            page.wait_for_function(SHINY_IDLE_JS)
        else:
            raise ValueError(f'unknown step {action}')


def is_local(url: str) -> bool:
    return (urlparse(url).hostname or '') in ('localhost', '127.0.0.1')


class Capturer:
    """Holds one browser and one logged-in context per user."""

    def __init__(self, browser, base_url: str, out_dir: str,
                 ignore_https_errors: bool):
        self.browser = browser
        self.base_url = base_url.rstrip('/') + '/'
        self.out_dir = out_dir
        self.ignore_https_errors = ignore_https_errors
        self.contexts: dict[tuple[str | None, tuple[int, int]], object] = {}
        #: slug -> upstream base URL, from --direct-app (see parse_args).
        self.direct_apps: dict[str, str] = {}

    def url(self, path: str) -> str:
        return urljoin(self.base_url, path.lstrip('/'))

    def direct_target(self, shot: Shot) -> tuple[str, str] | None:
        """(slug, upstream) when the shot is an app captured directly."""
        for slug, upstream in self.direct_apps.items():
            prefix = f'/apps/{slug}/'
            if shot.path.startswith(prefix):
                return slug, upstream.rstrip('/') + '/' + shot.path[len(prefix):]
        return None

    def direct_context(self, shot: Shot):
        """A context that sends the identity headers forward_auth would set
        (E16), for an app reached without the proxy."""
        headers = {'X-Rewi-User-Id': shot.user or '',
                   'X-Rewi-User-Name': shot.user or '',
                   'X-Rewi-Sysadmin': 'true' if shot.user == 'sysadmin_rewi'
                   else 'false'}
        context = self.browser.new_context(
            viewport={'width': shot.viewport[0], 'height': shot.viewport[1]},
            extra_http_headers=headers, device_scale_factor=1,
            locale='en-US', reduced_motion='reduce')
        context.add_init_script(HIDE_SCRIPT)
        self.contexts[('direct:' + shot.name, shot.viewport)] = context
        return context

    def context(self, user: str | None, viewport: tuple[int, int]):
        key = (user, viewport)
        if key not in self.contexts:
            context = self.browser.new_context(
                viewport={'width': viewport[0], 'height': viewport[1]},
                ignore_https_errors=self.ignore_https_errors,
                device_scale_factor=1, locale='en-US',
                reduced_motion='reduce')
            # Hide non-product overlays (the dev debug toolbar) on every page
            # before anything is clicked: the toolbar intercepts clicks.
            context.add_init_script(HIDE_SCRIPT)
            if user:
                self.login(context, user)
            self.contexts[key] = context
        return self.contexts[key]

    def login(self, context, user: str) -> None:
        password = password_for(user)
        if not password:
            raise RuntimeError(f'no password for {user}: set REWI_SEED_PASSWORD'
                               )
        page = context.new_page()
        try:
            page.goto(self.url('/user/login'), wait_until='domcontentloaded')
            page.fill('#field-login', user)
            page.fill('#field-password', password)
            with page.expect_navigation(wait_until='domcontentloaded'):
                page.press('#field-password', 'Enter')
            if '/user/login' in page.url:
                raise RuntimeError(f'login failed for {user}')
        finally:
            page.close()

    def capture(self, shot: Shot) -> list[str]:
        """Take one screenshot; return the outline selectors not found."""
        direct = self.direct_target(shot)
        if direct:
            page = self.direct_context(shot).new_page()
            target = direct[1]
        else:
            page = self.context(shot.user, shot.viewport).new_page()
            target = self.url(shot.path)
        page.set_default_timeout(shot.timeout_ms)
        try:
            response = page.goto(target, wait_until='networkidle',
                                 timeout=shot.timeout_ms)
            if response is not None and response.status >= 400:
                raise RuntimeError(f'{shot.path} answered {response.status}')
            if shot.wait_for:
                page.wait_for_selector(shot.wait_for, state='attached')
            page.add_style_tag(content=HIDE_CSS)
            run_steps(page, shot.steps)
            page.wait_for_timeout(shot.settle_ms)
            missing = page.evaluate(ANNOTATE_JS, [list(shot.outlines),
                                                  OUTLINE_COLOR])
            path = os.path.join(self.out_dir, shot.name + '.png')
            if shot.clip:
                box = page.locator(shot.clip).first.bounding_box()
                if box is None:
                    raise RuntimeError(f'clip {shot.clip} not visible')
                page.screenshot(path=path, full_page=True, clip={
                    'x': max(0, box['x'] - shot.pad),
                    'y': max(0, box['y'] - shot.pad),
                    'width': box['width'] + 2 * shot.pad,
                    'height': box['height'] + 2 * shot.pad})
            else:
                page.screenshot(path=path, full_page=shot.full_page)
            return missing
        finally:
            page.close()

    def close(self) -> None:
        for context in self.contexts.values():
            context.close()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--url', default=os.environ.get('PORTAL_URL'),
                        help='Portal base URL (default: $PORTAL_URL)')
    parser.add_argument('--out', default=DEFAULT_OUT,
                        help='Output directory (default: docs/assets/screenshots)')
    parser.add_argument('--only', nargs='+', metavar='NAME',
                        help='Capture only these shots')
    parser.add_argument('--list', action='store_true',
                        help='List the shots and exit')
    parser.add_argument('--direct-app', action='append', default=[],
                        metavar='SLUG=URL',
                        help='Capture /apps/SLUG/ shots from the app container '
                             'at URL (e.g. solar-camtrap-sim=http://'
                             'app-solar-sim:3838), sending the identity '
                             'headers forward_auth would add. Only for '
                             'capturing an app when the proxy route is '
                             'unusable; run on the compose "web" network.')
    parser.add_argument('--insecure', action='store_true',
                        help='Ignore TLS errors (always on for localhost)')
    args = parser.parse_args(argv)
    if not args.list and not args.url:
        parser.error('set --url or PORTAL_URL')
    args.direct_apps = {}
    for item in args.direct_app:
        slug, sep, url = item.partition('=')
        if not sep or not slug or not url.startswith(('http://', 'https://')):
            parser.error('--direct-app needs SLUG=http(s)://host:port')
        args.direct_apps[slug] = url
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    shots = select_shots(args.only)
    if args.list:
        for shot in shots:
            print('{:22} {:14} {:50} -> {}'.format(
                shot.name, shot.user or 'anonymous', shot.path, shot.docs))
        return 0

    from playwright.sync_api import sync_playwright

    os.makedirs(args.out, exist_ok=True)
    failures = 0
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        capturer = Capturer(browser, args.url, args.out,
                            ignore_https_errors=args.insecure or is_local(args.url))
        capturer.direct_apps = args.direct_apps
        try:
            for shot in shots:
                try:
                    missing = capturer.capture(shot)
                except Exception as error:  # noqa: BLE001 - report every shot, then fail
                    failures += 1
                    print(f'FAIL {shot.name}: {error}',
                          file=sys.stderr)
                    continue
                note = '' if not missing else '  (outline not found: {})'.format(
                    ', '.join(missing))
                print(f'ok   {shot.name}{note}')
        finally:
            capturer.close()
            browser.close()
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
