# encoding: utf-8
"""IRewiInsight: how a CKAN plugin adds an in-portal page to the app gallery.

This is the first of the three R29 extension routes (architecture.md section
10.4): a page served by a CKAN blueprint, as opposed to a container app in
apps/registry.yaml or an IResourceView. Implementing it is all a plugin has to
do; ``rewi_apps`` lists the page on ``/apps`` (and ``/insights/apps``) for the
users its ``access`` allows.

Other components import this module behind ``try/except ImportError`` so they
keep working if ``rewi_apps`` is not installed, which is why it has no
dependencies beyond CKAN's own plugin machinery.
"""
from ckan.plugins.interfaces import Interface


class IRewiInsight(Interface):
    """Contribute insight pages to the ``/apps`` gallery and Explore menu."""

    def rewi_insights(self):
        """Return a list of dicts describing this plugin's insight pages.

        Keys:

        ``slug`` (required)
            Stable identifier, unique across all plugins, e.g. ``'coverage'``.
        ``title`` (required)
            Card and menu label.
        ``blueprint`` (required unless ``url`` is given)
            The Flask endpoint passed to ``h.url_for``, e.g.
            ``'rewi_insights.coverage'``. (``endpoint`` is accepted as an
            alias; architecture.md calls it ``blueprint``.)
        ``url``
            Optional instead of ``blueprint``: a site-relative path (or https
            URL) for a page that is not a Flask endpoint. ``blueprint`` wins
            when both are given. The theme's Explore menu reads the same key.
        ``access``
            ``'public'`` (default), ``'logged_in'`` or ``'org_member'`` --
            the same vocabulary as ``audience`` in apps/registry.yaml. This
            only controls *visibility* in the gallery; the page's own view
            must still enforce access itself.
        ``icon``
            Font Awesome icon name without the ``fa-`` prefix, e.g. ``'map'``.
        ``description``
            One or two sentences for the gallery card.

        :rtype: list of dict
        """
        return []
