# encoding: utf-8
"""The shipped ckanext-pages pages (theme/pages.py).

The first tests are plain Python; the last class needs the CKAN test stack
with ckanext-pages (``make test``).
"""
import pytest

from ckanext.rewi_schemas.theme import nav, pages


def test_every_linked_page_is_shipped():
    """The header's About link and the footer's tiers link must resolve."""
    names = {page.name for page in pages.shipped_pages()}
    assert nav.DEFAULT_ABOUT_PATH == '/pages/about'
    assert {'about', 'tiers'} <= names


def test_shipped_pages_parse():
    for page in pages.shipped_pages():
        assert page.title
        assert page.content.strip()
        assert not page.content.startswith('---')
        # ckanext-pages renders plain Markdown (no tables extension).
        assert '\n|' not in page.content, page.name


def test_tiers_page_states_the_r20_r21_rules():
    tiers = {p.name: p for p in pages.shipped_pages()}['tiers']
    text = ' '.join(tiers.content.split())
    assert 'CC BY-SA 4.0' in text and 'CC0' not in text
    assert 'owner-managed' in text and 'hidden' in text
    assert 'time-limited' in text
    assert 'single exception' in text
    assert 'opt in' in text
    assert 'Private data cannot be pooled' in text


def test_getting_started_holds_the_questions():
    shipped = {p.name: p for p in pages.shipped_pages()}
    assert shipped['about'].title == 'About'
    assert '### ' not in shipped['about'].content
    getting_started = shipped['getting-started']
    assert getting_started.title == 'Getting started'
    questions = [line[4:] for line in getting_started.content.splitlines()
                 if line.startswith('### ')]
    assert 5 <= len(questions) <= 8
    assert all(q.endswith('?') for q in questions)


def test_collapse_questions_wraps_question_sections_only():
    html = ('<h2>Intro</h2><p>Kept.</p>'
            '<h3>Not a question</h3><p>Also kept.</p>'
            '<h2>FAQ</h2>'
            '<h3>Do I need <em>an</em> account?</h3><p>No.</p><ul><li>x</li></ul>'
            '<h3>How?</h3><p>Like this.</p>'
            '<h2>More</h2><p>After.</p>')
    out = str(pages.collapse_questions(html))
    assert out.count('<details class="rewi-faq">') == 2
    assert ('<summary class="rewi-faq__question">Do I need <em>an</em> '
            'account?</summary><div class="rewi-faq__answer"><p>No.</p>'
            '<ul><li>x</li></ul></div></details>') in out
    assert '<h3>Not a question</h3><p>Also kept.</p>' in out
    # The last answer stops at the next section heading.
    assert '<p>Like this.</p></div></details>\n<h2>More</h2><p>After.</p>' in out


def test_front_matter_is_required():
    with pytest.raises(ValueError):
        pages.parse('x', 'no front matter')
    with pytest.raises(ValueError):
        pages.parse('x', '---\norder: 1\n---\nbody')
    page = pages.parse('x', '---\ntitle: T\norder: 3\n---\n\nBody\n')
    assert (page.title, page.order, page.content) == ('T', '3', 'Body\n')


#: The column ckanext-pages' newest migration (1725892d1d94) adds. Its model
#: has it too, so a table that create_all() made already has it.
_PAGES_HEAD_COLUMN = 'revisions'


def _adopt_create_all_pages_table():
    """Stamp the pages migrations as applied when create_all() made the table.

    ckanext-pages declares ``Page`` on CKAN's shared ``toolkit.BaseModel``
    metadata. Any earlier fixture in the session that calls
    ``metadata.create_all()`` (ckanext-validation's ``create_tables()``, used
    by the access, research, warehouse and seed fixtures) therefore creates
    ``ckanext_pages`` at the model's current shape, with no
    ``pages_alembic_version`` row. ``clean_db`` only empties tables once they
    exist, so the table survives into this test. The first pages migration
    checks whether the table exists, but the second one
    (``ADD COLUMN revisions``) does not, so ``migrate_db_for('pages')`` fails
    with DuplicateColumn.

    Production is unaffected: the entrypoint runs ``ckan db upgrade`` before
    ``validation init-db``. Here a table that already has the head column is
    the head schema, so it is stamped rather than migrated. A missing table,
    or one without the column, still goes through the real migrations.
    """
    import sqlalchemy as sa
    from alembic import command
    from ckan import model
    from ckan.cli import db as ckan_db

    inspector = sa.inspect(model.meta.engine)
    if not inspector.has_table('ckanext_pages'):
        return
    columns = {c['name'] for c in inspector.get_columns('ckanext_pages')}
    if _PAGES_HEAD_COLUMN not in columns:
        return
    if (ckan_db.current_revision('pages') or '').endswith('(head)'):
        return
    # ckan.cli.db has no public "stamp" command. _repo_for_plugin is the
    # helper its own upgrade/downgrade commands use to point the repo at a
    # plugin's alembic.ini.
    with ckan_db._repo_for_plugin('pages') as repo:
        repo.setup_migration_version_control()
        command.stamp(repo.alembic_config, 'head')


@pytest.mark.ckan_config('ckan.plugins', 'rewi_theme pages')
@pytest.mark.usefixtures('with_plugins', 'clean_db')
class TestEnsurePages:

    @pytest.fixture(autouse=True)
    def _pages_tables(self, with_plugins, clean_db, migrate_db_for):
        _adopt_create_all_pages_table()
        migrate_db_for('pages')

    def test_creates_missing_then_keeps_edits(self, app):
        from ckan.plugins import toolkit
        result = pages.ensure_pages()
        assert result == {'about': 'created', 'getting-started': 'created',
                          'tiers': 'created'}
        response = app.get('/pages/tiers')
        assert response.status_code == 200
        assert 'Data sharing tiers' in response.body

        site_user = toolkit.get_action('get_site_user')(
            {'ignore_auth': True}, {})
        toolkit.get_action('ckanext_pages_update')(
            {'user': site_user['name'], 'ignore_auth': True},
            {'page': 'about', 'name': 'about', 'title': 'Edited',
             'content': 'Edited by an admin', 'page_type': 'page'})
        assert pages.ensure_pages() == {
            'about': 'kept', 'getting-started': 'kept', 'tiers': 'kept'}
        assert 'Edited by an admin' in app.get('/pages/about').body

        assert pages.ensure_pages(overwrite=True) == {
            'about': 'updated', 'getting-started': 'updated',
            'tiers': 'updated'}
        assert 'Edited by an admin' not in app.get('/pages/about').body

    def test_home_getting_started_collapses(self, app):
        pages.ensure_pages()
        body = app.get('/').body
        assert 'id="getting-started"' in body
        assert body.count('<details class="rewi-faq">') >= 5
