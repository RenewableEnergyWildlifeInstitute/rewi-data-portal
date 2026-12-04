"""Browse at phone width and without JavaScript (browser tests)."""
import pytest

from portal import ANONYMOUS  # noqa: F401  (portal fixture's module)

pytestmark = [pytest.mark.portal, pytest.mark.browser]

NARROW_PAGES = ['/search?q=pronghorn', '/search?tab=organizations&q=a', '/']


@pytest.fixture(scope='module')
def browser():
    sync_api = pytest.importorskip('playwright.sync_api')
    with sync_api.sync_playwright() as playwright:
        try:
            instance = playwright.chromium.launch()
        except Exception as exc:  # browsers not installed
            pytest.skip('Chromium not available: {}'.format(exc))
        yield instance
        instance.close()


@pytest.mark.parametrize('path', NARROW_PAGES)
def test_no_horizontal_scroll_at_320px(portal, browser, path):
    context = browser.new_context(ignore_https_errors=portal.verify is False,
                                  viewport={'width': 320, 'height': 640})
    try:
        page = context.new_page()
        page.goto(portal.abs(path))
        assert page.evaluate(
            'document.documentElement.scrollWidth <= window.innerWidth')
        if path.startswith('/search'):
            # The five tabs wrap instead of scrolling.
            tops = page.eval_on_selector_all(
                '[data-testid=search-tabs] a',
                'els => els.map(e => e.getBoundingClientRect().top)')
            assert len(tops) == 5 and len(set(tops)) >= 2
    finally:
        context.close()


def test_browse_works_without_javascript(portal, browser):
    context = browser.new_context(ignore_https_errors=portal.verify is False,
                                  java_script_enabled=False)
    try:
        page = context.new_page()
        page.goto(portal.abs('/'))
        page.click('[data-nav=search] > a')
        assert page.url.endswith('/search')
        page.click('[data-tab=datasets]')
        assert 'tab=datasets' in page.url
        # Access starts open; its first value is a plain link.
        page.locator(
            '.rewi-facet[data-facet=rewi_access_tier] li a').first.click()
        assert 'rewi_access_tier=' in page.url
        page.select_option('#field-order-by', 'title_string asc')
        page.click('.control-order-by button[type=submit]')
        assert 'sort=title_string' in page.url
        page.goto(portal.abs('/dataset'))
        assert '/search?tab=datasets' in page.url
    finally:
        context.close()
