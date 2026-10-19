# encoding: utf-8
"""``rewi_seed``: the demo-data seeder (``ckan rewi-seed``).

Loaded only by the dev and staging overlays (deploy/config/*/90-*.ini add
it to ``ckan.plugins``) and CI. Even when loaded it does nothing unless
``rewi.seed.enabled = true``: two independent switches stand between
production and a set of users with published demo passwords.
"""
import ckan.plugins as plugins

from ckanext.rewi_schemas.seed import builder, cli


class RewiSeedPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.IConfigDeclaration)

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('rewi_seed')
        declaration.declare_bool(key.rewi.seed.enabled, False).set_description(
            'Allow `ckan rewi-seed demo|tokens`. True only in the dev and '
            'staging overlays and CI; never in production.')
        declaration.declare(key.rewi.seed.password_env,
                            builder.DEFAULT_PASSWORD_ENV).set_description(
            'Environment variable holding the demo users\' password; '
            '<NAME>_<USER> overrides it per user. Without either, new '
            'users get a random password, printed once.')
