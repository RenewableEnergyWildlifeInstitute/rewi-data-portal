# encoding: utf-8
"""The home page's About and FAQ text (theme/texts.py, theme/content/).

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


def test_faq_headings_are_all_questions():
    faq = texts.read(texts.FAQ)
    headings = re.findall(r'^(#+) (.*)$', faq, re.MULTILINE)
    assert 5 <= len(headings) <= 8
    assert all(level == '##' and text.endswith('?') for level, text in headings)


def test_about_has_sections_and_no_questions():
    about = texts.read(texts.ABOUT)
    headings = re.findall(r'^(#+) (.*)$', about, re.MULTILINE)
    assert headings
    assert all(level == '##' and not text.endswith('?')
               for level, text in headings)


def test_texts_link_only_to_live_addresses():
    """No links to the retired /pages/ URLs; links are absolute, because
    the same text is served from / and from /docs/."""
    for name in (texts.ABOUT, texts.FAQ):
        text = texts.read(name)
        assert '/pages/' not in text, name
        for target in re.findall(r'\]\(([^)]+)\)', text):
            assert target.startswith(('/', 'https://')), (name, target)
        # The portal renders the files without the tables extension.
        assert '\n|' not in text, name
