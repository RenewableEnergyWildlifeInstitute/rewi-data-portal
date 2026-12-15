# encoding: utf-8
"""``rewi_access``: access tiers, the download gate, the META-ONLY
request/grant workflow, membership requests, flat organizations and the
governance trail (architecture.md 5.4 and 6; R1, R2, R12, R17-R22,
R26-R28).

Where each enforcement point of architecture.md 6.4 lives:

====  ==========================================================
E1    validators.rewi_tier_to_private (CKAN's permission labels)
E2    middleware.make_middleware (every download endpoint)
E3    auth.rewi_resource_download / policy.decide
E4    redaction.after_dataset_show, redaction.package_search and the
      other chained read actions in redaction.py; activity.py for
      activity snapshots
E5    redaction.before_dataset_index and redaction.package_search
E6    auth.datastore_search / datastore_search_sql (+ 20-access.ini)
E7    auth.resource_validation_show / rewi_package_validation_show
E8    templates/package/resource_read.html (h.rewi_can_download)
E9    20-access.ini (ckan.auth.*)
E10   auth.bulk_update_public / bulk_update_private
E11   20-access.ini
E12   20-access.ini + h.csrf_input() in every form
E13   validators.rewi_require_upload_for_restricted
E17   validators.rewi_generalize_spatial, redaction (sees_exact),
      study_area.py (page maps), activity snapshots
E18   comments.py (every ckanext-comments auth function, chained)
====  ==========================================================

Flat organizations (R28): actions.organization_create/update and
auth/actions.member_create. Governance (R12): audit.py and governance.py.
"""
from ckan import plugins
from ckan.plugins import toolkit

from ckanext.rewi_schemas.access import (actions, audit, auth, cli,
                                         helpers, middleware, redaction,
                                         validators, views)
from ckanext.rewi_schemas.access import config as cfg

#: Plugins whose actions and auth functions rewi_access chains onto
#: (actions.py, auth.py, activity.py, comments.py).
CHAINED_PLUGINS = ('datastore', 'validation', 'rewi_schemas', 'activity',
                   'comments')


class RewiAccessPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.IValidators)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IPackageController, inherit=True)
    plugins.implements(plugins.IMiddleware, inherit=True)
    plugins.implements(plugins.ISignal)
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.ITemplateHelpers)

    # IConfigurer

    def update_config(self, config_):
        # Relative to this file: access/templates and access/assets.
        toolkit.add_template_directory(config_, 'templates')
        toolkit.add_resource('assets', 'rewi_access')
        from ckanext.rewi_schemas.access import org_activity
        org_activity.register_types()

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('REWI access tiers and grants (rewi_access)')
        access = key.rewi.access
        defaults = cfg.DEFAULTS
        declaration.declare_int(
            access.default_grant_days,
            defaults['rewi.access.default_grant_days']).set_description(
            'Length of a Restricted Access download grant when the owner '
            'does not choose one (days).')
        declaration.declare_int(
            access.max_grant_days,
            defaults['rewi.access.max_grant_days']).set_description(
            'Longest Restricted Access download grant an owner may give '
            '(days).')
        declaration.declare_int(
            access.request_expiry_days,
            defaults['rewi.access.request_expiry_days']).set_description(
            'Pending access requests expire after this many days '
            '(ckan rewi-access expire).')
        declaration.declare_int(
            access.reminder_days,
            defaults['rewi.access.reminder_days']).set_description(
            'Grantees are reminded this many days before a grant ends.')
        declaration.declare_int(
            access.embargo_reminder_days,
            defaults['rewi.access.embargo_reminder_days']).set_description(
            "A dataset's Administrators and Data Managers are reminded this "
            'many days before its embargo ends (ckan rewi-access '
            'lift-embargoes).')
        declaration.declare(
            access.public_license_id,
            defaults['rewi.access.public_license_id']).set_description(
            'Licence of Public datasets, set from the tier: CC BY-SA 4.0 '
            '(cc-by-sa). Client decision 2026-12-11 (architecture.md 15).')
        declaration.declare_list(
            access.public_license_ids,
            defaults['rewi.access.public_license_ids'].split()
        ).set_description(
            'Licences a Public dataset is accepted with (space-separated '
            'licence ids); the form sets public_license_id. Default '
            'cc-by-sa.')
        declaration.declare(
            access.meta_only_license_id,
            defaults['rewi.access.meta_only_license_id']).set_description(
            'Licence of Restricted Access datasets, set from the tier: owner-'
            'managed, files by grant (rewi-restricted-grant).')
        declaration.declare(
            access.private_license_id,
            defaults['rewi.access.private_license_id']).set_description(
            'Licence of Private datasets, set from the tier: files kept '
            'within the organization (rewi-hidden).')
        declaration.declare_list(access.search_extra_fields, []
                                 ).set_description(
            'Extra Solr fields non-sysadmins may request in package_search '
            'fl / facet.field (space-separated).')
        declaration.declare_bool(
            access.email_verification,
            defaults['rewi.access.email_verification']).set_description(
            'Accounts registered through the web form stay pending until '
            'their owner opens the activation link mailed to them. Needs '
            'working SMTP (without it the link is only logged).')
        declaration.declare_int(
            access.verification_hours,
            defaults['rewi.access.verification_hours']).set_description(
            'How long an activation link stays valid (hours).')
        declaration.declare(
            key.rewi.sensitive_taxa.path,
            defaults['rewi.sensitive_taxa.path']).set_description(
            "REWI's list of sensitive taxa (CSV with scientificName, "
            'taxonRank, reason, status, addedInVersion). Datasets naming '
            'a listed taxon cannot show an exact study area. Empty: the '
            'copy vendored from the REWI portal standards.')
        study_area = key.rewi.study_area
        declaration.declare(
            study_area.tiles_url, defaults['rewi.study_area.tiles_url']
        ).set_description(
            'Street map under the study area maps: an https URL template. '
            'Default: OpenStreetMap. Set it empty for Census outlines only, '
            'with no third-party requests. Tiles are never requested above '
            'zoom 9.')
        declaration.declare(
            study_area.tiles_attribution,
            defaults['rewi.study_area.tiles_attribution']).set_description(
            'Attribution shown with the tiles (HTML).')
        declaration.declare_int(
            study_area.tiles_max_zoom,
            defaults['rewi.study_area.tiles_max_zoom']).set_description(
            'Highest zoom at which tiles are requested; values above 9 are '
            'treated as 9.')
        declaration.declare_bool(
            key.rewi.governance.allow_activity_purge,
            defaults['rewi.governance.allow_activity_purge']
        ).set_description(
            'CKAN 2.12: allow sysadmins to purge activities. Keep false: the '
            'activity stream is the governance trail (R12).')
        comments = key.rewi.comments
        declaration.declare_list(
            comments.package_types,
            defaults['rewi.comments.package_types'].split()
        ).set_description(
            'Dataset types whose pages have a discussion (ckanext-comments; '
            'space-separated). Threads on other records are refused.')
        declaration.declare_int(
            comments.auto_approve_after,
            defaults['rewi.comments.auto_approve_after']).set_description(
            'Comments by a user in no organization wait for approval until '
            'this many of their comments have been approved (0: never '
            'hold comments).')
        declaration.declare_int(
            comments.max_per_hour,
            defaults['rewi.comments.max_per_hour']).set_description(
            'Most comments one user may post in an hour (sysadmins exempt).')
        declaration.declare_int(
            comments.max_length,
            defaults['rewi.comments.max_length']).set_description(
            'Longest comment, in characters.')

    # IValidators

    def get_validators(self):
        return validators.get_validators()

    # IAuthFunctions

    def get_auth_functions(self):
        loaded = [name for name in CHAINED_PLUGINS
                  if plugins.plugin_loaded(name)]
        return auth.get_auth_functions(loaded)

    # IActions

    def get_actions(self):
        return actions.get_actions([name for name in CHAINED_PLUGINS
                                    if plugins.plugin_loaded(name)])

    # IPackageController

    def after_dataset_show(self, context, pkg_dict):
        redaction.after_dataset_show(context, pkg_dict)

    def before_dataset_index(self, pkg_dict):
        return redaction.before_dataset_index(pkg_dict)

    # IMiddleware

    def make_middleware(self, app, config):
        return middleware.make_middleware(app, config)

    # ISignal

    def get_signal_subscriptions(self):
        subscriptions = audit.get_subscriptions()
        # Not plugin_loaded('comments'): ckanext-comments comes after
        # rewi_access in ckan.plugins, so it is not loaded yet when this
        # runs. Its signals only fire when it is, so subscribing whenever
        # the package is installed is harmless.
        try:
            from ckanext.rewi_schemas.access import comments
            subscriptions.update(comments.get_subscriptions())
        except ImportError:
            pass
        return subscriptions

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # IBlueprint

    def get_blueprint(self):
        return views.get_blueprints()

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()
