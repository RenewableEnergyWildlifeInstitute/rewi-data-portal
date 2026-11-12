# encoding: utf-8
"""The /search sidebar with rewi_theme loaded: collapsible filter groups and
the taxa checklist (theme/templates/snippets/facet_list.html)."""
import pytest

pytest.importorskip('ckan.tests.factories')

from .conftest import PLUGINS, ckan_markers  # noqa: E402

pytestmark = ckan_markers('rewi_theme ' + PLUGINS)


def test_search_page_taxa_checklist_and_collapsible_filters(app, world):
    world.make_dataset(world.alpha_editor, world.alpha, title='Cats',
                       rewi_taxa=['Puma concolor', 'Lynx rufus'])
    body = app.get('/search', query_string=[
        ('q', 'cats'), ('rewi_taxa', 'Puma concolor')]).body
    start = body.index('data-testid="facet-checklist-rewi_taxa"')
    form = body[start:body.index('</form>', start)]
    # Alphabetical; the value in use is checked.
    assert form.index('value="Lynx rufus"') < form.index(
        'value="Puma concolor"')
    assert ('name="rewi_taxa" value="Puma concolor" '
            'id="facet-rewi_taxa-2" checked') in form
    # The checklist keeps the query; it replaces its own values.
    assert '<input type="hidden" name="q" value="cats" />' in form
    assert 'type="hidden" name="rewi_taxa"' not in form
    # Filter groups collapse; only the one in use starts open.
    assert body.count('class="rewi-facet__group" open') == 1
    assert body.count('class="rewi-facet__group"') > 5
