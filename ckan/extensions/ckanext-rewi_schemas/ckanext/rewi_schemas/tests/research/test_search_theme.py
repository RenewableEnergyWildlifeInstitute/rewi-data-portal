# encoding: utf-8
"""The /search sidebar with rewi_theme loaded: collapsible filter groups and
the taxa checklist (theme/templates/snippets/facet_list.html)."""
import re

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
    assert re.search(r'name="rewi_taxa" value="Puma concolor" '
                     r'id="[\w-]+" checked', form)
    # Species sit under their taxon group.
    assert form.index('value="Mammals/Terrestrial Mammals"') < form.index(
        'value="Lynx rufus"')
    # The checklist keeps the query; it replaces its own values.
    assert '<input type="hidden" name="q" value="cats" />' in form
    assert 'type="hidden" name="rewi_taxa"' not in form
    # Filter groups collapse; the one in use and Access start open. There
    # is no Type group: Browse's tabs pick the type.
    assert body.count('class="rewi-facet__group" open') == 2
    assert 'data-facet="dataset_type"' not in body
    assert body.count('class="rewi-facet__group"') > 5
