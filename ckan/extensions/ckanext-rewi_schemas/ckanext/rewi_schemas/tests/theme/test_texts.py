# encoding: utf-8
"""The home page's About the portal text (theme/texts.py, theme/content/).

Plain Python: no CKAN app, database or Solr.
"""
import re

from ckanext.rewi_schemas.theme import texts


def test_collapse_questions_wraps_question_sections_only():
    html = ('<h2>Intro</h2><p>Kept.</p>'
            '<h3>Not a question</h3><p>Also kept.</p>'
            '<h2>FAQ</h2>'
            '<h3>Do I need <em>an</em> account?</h3><p>No.</p><ul><li>x</li></ul>'
            '<h3>How?</h3><p>Like this.</p>'
            '<h2>More</h2><p>After.</p>')
    out = str(texts.collapse_questions(html))
    assert out.count('<details class="rewi-faq">') == 2
    assert ('<summary class="rewi-faq__question">Do I need <em>an</em> '
            'account?</summary><div class="rewi-faq__answer"><p>No.</p>'
            '<ul><li>x</li></ul></div></details>') in out
    assert '<h3>Not a question</h3><p>Also kept.</p>' in out
    # The last answer stops at the next section heading.
    assert '<p>Like this.</p></div></details>\n<h2>More</h2><p>After.</p>' in out


def test_shift_headings_moves_every_level_down_one():
    html = '<h2>A</h2><p>x</p><h3 class="c">B</h3><header>keep</header></h2>'
    assert texts.shift_headings(html) == (
        '<h3>A</h3><p>x</p><h4 class="c">B</h4><header>keep</header></h3>')


def test_render_shifts_headings_and_skips_empty_text():
    def to_html(text):
        return '<h2>{}</h2>'.format(text.strip('# \n'))
    assert str(texts.render('## Title\n', to_html)) == '<h3>Title</h3>'
    assert str(texts.render('  \n', to_html)) == ''


def test_missing_file_reads_as_empty(tmp_path):
    assert texts.read('nothing-here', directory=str(tmp_path)) == ''


def test_split_intro_separates_text_before_the_first_section():
    assert texts.split_intro('Intro.\n\nMore.\n\n## A?\nx\n## B?\ny\n') == (
        'Intro.\n\nMore.', '## A?\nx\n## B?\ny')
    assert texts.split_intro('Only intro.\n') == ('Only intro.', '')
    assert texts.split_intro('## A?\nx') == ('', '## A?\nx')


def test_about_is_an_intro_then_questions():
    intro, questions = texts.split_intro(texts.read(texts.ABOUT))
    # A short introduction, without headings.
    assert intro and '#' not in intro
    assert len(intro.split()) <= 120
    headings = re.findall(r'^(#+) (.*)$', questions, re.MULTILINE)
    assert 6 <= len(headings) <= 10
    assert all(level == '##' and text.endswith('?') for level, text in headings)


def test_texts_link_only_to_live_addresses():
    """No links to the retired /pages/ URLs; links are absolute, because
    the same text is served from / and from /docs/."""
    text = texts.read(texts.ABOUT)
    assert '/pages/' not in text
    for target in re.findall(r'\]\(([^)]+)\)', text):
        assert target.startswith(('/', 'https://')), target
    # The portal renders the file without the tables extension.
    assert '\n|' not in text
