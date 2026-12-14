# encoding: utf-8
"""The home page's About the portal text: a short introduction followed
by the frequently asked questions.

The text is one Markdown file, ``theme/content/about.md``. The
documentation site includes the same file (``docs/about.md``), so the
portal and the docs never disagree. The file is the repository's text,
edited like code; there is no editor in the portal.
"""
import os
import re

from markupsafe import Markup

CONTENT_DIR = os.path.join(os.path.dirname(__file__), 'content')

ABOUT = 'about'

_HEADING_TAG = re.compile(r'<(/?)h([1-5])(?=[\s>])')

#: A level-3 heading whose text ends in "?" and everything after it up to
#: the next level-2 or level-3 heading.
_QUESTION = re.compile(
    r'<h3>(?P<question>(?:(?!</h3>).)*\?)\s*</h3>(?P<answer>.*?)(?=<h[23][ >]|\Z)',
    re.DOTALL)


def read(name: str, directory: str = CONTENT_DIR) -> str:
    """The Markdown of ``content/<name>.md``, or '' when it is missing."""
    try:
        with open(os.path.join(directory, name + '.md'),
                  encoding='utf-8') as fh:
            return fh.read()
    except FileNotFoundError:
        return ''


def split_intro(markdown_text: str) -> tuple:
    """The text before the first ``##`` heading (the introduction) and the
    rest (the questions), each stripped."""
    match = re.search(r'^## ', markdown_text, re.MULTILINE)
    if not match:
        return markdown_text.strip(), ''
    return (markdown_text[:match.start()].strip(),
            markdown_text[match.start():].strip())


def shift_headings(html: str) -> str:
    """Move every heading one level down (h2 becomes h3), so a file's
    ``##`` sections sit under the home page's own ``<h2>`` section title."""
    return _HEADING_TAG.sub(
        lambda m: '<{}h{}'.format(m.group(1), int(m.group(2)) + 1), html)


def collapse_questions(html: str) -> Markup:
    """Turn each ``<h3>Question?</h3>`` section into a collapsible
    ``<details>``. Without JavaScript the browser still opens and closes
    them."""
    return Markup(_QUESTION.sub(
        lambda m: ('<details class="rewi-faq"><summary class="rewi-faq__question">'
                   '{}</summary><div class="rewi-faq__answer">{}</div>'
                   '</details>\n').format(m.group('question').strip(),
                                          m.group('answer').strip()),
        str(html)))


def render(markdown_text: str, to_html) -> Markup:
    """The text as HTML for the home page, headings one level down.

    ``to_html`` turns Markdown into HTML (CKAN's ``h.render_markdown`` in
    the portal). The files are the repository's own text, so HTML is
    allowed and not sanitised.
    """
    if not markdown_text.strip():
        return Markup('')
    return Markup(shift_headings(str(to_html(markdown_text))))
