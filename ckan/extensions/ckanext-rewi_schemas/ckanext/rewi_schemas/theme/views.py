# encoding: utf-8
"""Redirects from the retired ckanext-pages URLs.

About, Data sharing tiers and Getting started used to be ckanext-pages
pages. Their text now lives on the home page and in the documentation
(theme/texts.py), and these old addresses redirect there permanently so
bookmarks and links from elsewhere keep working.
"""
from flask import Blueprint, redirect

#: Old /pages/<name> address -> where its text is now.
RETIRED_PAGES = {
    'about': '/#about',
    'tiers': '/docs/access-terms/',
    'getting-started': '/#faq',
}

rewi_theme_pages = Blueprint('rewi_theme_pages', __name__)


@rewi_theme_pages.route('/pages/<name>')
def retired_page(name):
    target = RETIRED_PAGES.get(name)
    if target is None:
        from ckan.plugins import toolkit
        toolkit.abort(404)
    return redirect(target, code=301)


def get_blueprints():
    return [rewi_theme_pages]
