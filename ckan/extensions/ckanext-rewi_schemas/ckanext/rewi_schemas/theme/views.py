# encoding: utf-8
"""Theme views: redirects from the retired ckanext-pages URLs, and an
organization's Papers tab.

Redirects from the retired ckanext-pages URLs.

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


rewi_theme_org = Blueprint('rewi_theme_org', __name__)


@rewi_theme_org.route('/organization/<id>/papers')
def organization_papers(id):
    """An organization's Papers tab: the papers it owns, beside its Datasets
    (datasets only) and Research Projects tabs."""
    from ckan import model
    from ckan.lib.helpers import Page
    from ckan.plugins import toolkit

    from ckanext.rewi_schemas.research import config as research_cfg
    from ckanext.rewi_schemas.research import links, search_params

    user = links.current_user()
    context = {'model': model, 'session': model.Session,
               'user': user.name if user else '', 'auth_user_obj': user,
               'for_view': True}
    try:
        org = toolkit.get_action('organization_show')(
            context, {'id': id, 'include_datasets': False})
    except (toolkit.ObjectNotFound, toolkit.NotAuthorized):
        return toolkit.abort(404, toolkit._('Organization not found'))
    rows = research_cfg.search_rows()
    try:
        page = max(int(toolkit.request.args.get('page', 1)), 1)
    except ValueError:
        page = 1
    result = toolkit.get_action('package_search')(dict(context), {
        'fq': '+dataset_type:{} +owner_org:{}'.format(
            research_cfg.PAPER, search_params.quote_value(org['id'])),
        'rows': rows, 'start': (page - 1) * rows,
        'sort': 'title_string asc', 'include_private': True})

    def pager_url(q=None, page=None):
        return toolkit.url_for('rewi_theme_org.organization_papers',
                               id=org['name'], page=page)

    page_obj = Page(collection=result['results'], page=page, url=pager_url,
                    item_count=result['count'], items_per_page=rows)
    page_obj.items = result['results']
    return toolkit.render('rewi_theme/organization_papers.html', {
        'group_dict': org, 'group_type': 'organization',
        'papers': result['results'], 'count': result['count'],
        'page': page_obj,
    })


def get_blueprints():
    return [rewi_theme_pages, rewi_theme_org]
