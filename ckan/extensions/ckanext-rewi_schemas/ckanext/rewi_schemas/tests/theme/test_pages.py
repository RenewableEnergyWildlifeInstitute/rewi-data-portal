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


def test_every_default_synthesis_topic_is_shipped():
    names = {page.name for page in pages.shipped_pages()}
    assert {'wind-and-wildlife', 'solar-and-biodiversity'} <= names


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
    assert 'CC BY 4.0' in text
    assert 'time-limited' in text
    assert 'single exception' in text
    assert 'opt in' in text


def test_about_page_is_the_faq():
    about = {p.name: p for p in pages.shipped_pages()}['about']
    assert about.title == 'About and Portal FAQ'
    questions = [line[4:] for line in about.content.splitlines()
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
        assert result == {'about': 'created', 'tiers': 'created',
                          'wind-and-wildlife': 'created',
                          'solar-and-biodiversity': 'created'}
        response = app.get('/pages/tiers')
        assert response.status_code == 200
        assert 'Data sharing tiers' in response.body

        site_user = toolkit.get_action('get_site_user')(
            {'ignore_auth': True}, {})
        toolkit.get_action('ckanext_pages_update')(
            {'user': site_user['name'], 'ignore_auth': True},
            {'page': 'about', 'name': 'about', 'title': 'Edited',
             'content': 'Edited by an admin', 'page_type': 'page'})
        assert set(pages.ensure_pages().values()) == {'kept'}
        assert 'Edited by an admin' in app.get('/pages/about').body

        assert set(pages.ensure_pages(overwrite=True).values()) == {
            'updated'}
        assert 'Edited by an admin' not in app.get('/pages/about').body


@pytest.mark.ckan_config('ckan.plugins', 'rewi_theme pages')
@pytest.mark.usefixtures('with_plugins', 'clean_db')
class TestSynthesis:
    """Topic pages list their blog posts (theme/synthesis.py)."""

    @pytest.fixture(autouse=True)
    def _pages_tables(self, with_plugins, clean_db, migrate_db_for):
        _adopt_create_all_pages_table()
        migrate_db_for('pages')
        pages.ensure_pages()

    def _post(self, name, topic, date, private=False):
        from ckan.plugins import toolkit
        site_user = toolkit.get_action('get_site_user')(
            {'ignore_auth': True}, {})
        return toolkit.get_action('ckanext_pages_update')(
            {'user': site_user['name'], 'ignore_auth': True},
            {'page': name, 'name': name, 'title': name.title(),
             'content': 'Body of ' + name, 'page_type': 'blog',
             'publish_date': date, 'private': private, 'rewi_topic': topic})

    def test_topic_page_lists_its_public_posts_newest_first(self, app):
        self._post('older-wind', 'wind-and-wildlife', '2026-01-01')
        self._post('newer-wind', 'wind-and-wildlife', '2026-06-01')
        self._post('solar-post', 'solar-and-biodiversity', '2026-03-01')
        self._post('draft-wind', 'wind-and-wildlife', '2026-07-01',
                   private=True)
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(app.get('/pages/wind-and-wildlife').body,
                             'html.parser')
        listed = [a['href'] for a in soup.select(
            '[data-testid=synthesis-posts] h3 a')]
        assert listed == ['/blog/newer-wind', '/blog/older-wind']
        crumbs = soup.select_one('.breadcrumb').get_text(' ', strip=True)
        assert 'Synthesis' in crumbs and 'Wind and Wildlife' in crumbs
        # About is not a topic: no article list, but its FAQ collapses.
        about = app.get('/pages/about').body
        assert 'synthesis-posts' not in about
        assert about.count('<details class="rewi-faq">') >= 5

    def test_post_links_back_to_its_topic(self, app):
        self._post('older-wind', 'wind-and-wildlife', '2026-01-01')
        self._post('newer-wind', 'wind-and-wildlife', '2026-06-01')
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(app.get('/blog/older-wind').body, 'html.parser')
        assert soup.select_one('.breadcrumb a[href="/pages/wind-and-wildlife"]')
        related = soup.select_one('[data-testid=synthesis-related]')
        assert [a['href'] for a in related.select('li a')] == [
            '/blog/newer-wind']

    def test_unknown_topic_is_rejected(self):
        from ckan.plugins import toolkit
        with pytest.raises(toolkit.ValidationError) as err:
            self._post('bad', 'not-a-topic', '2026-01-01')
        assert 'rewi_topic' in err.value.error_dict

    def test_header_lists_the_topics_then_all_articles(self, app):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(app.get('/').body, 'html.parser')
        links = [(a.get_text(strip=True), a['href'])
                 for a in soup.select('#rewi-subnav-synthesis a')]
        assert links == [
            ('Wind and Wildlife', '/pages/wind-and-wildlife'),
            ('Solar and Biodiversity', '/pages/solar-and-biodiversity'),
            ('All articles', '/blog')]
