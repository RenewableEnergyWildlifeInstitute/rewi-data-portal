"""Print a new API token for CKAN's site user, for ckanext-xloader.

xloader 2.x refuses to submit jobs until ``ckanext.xloader.api_token`` is set
("NOT_SET, please provide valid api token"), and the token can only be minted
once the database exists, so it cannot be baked into the image or passed in
as an env var at first boot. 10-rewi-config.sh therefore calls this once,
from the migrating ``ckan`` container, stores the token on the shared
ckan_storage volume and writes it into every container's ckan.ini.

The site user (named after ``ckan.site_id``) is CKAN's internal sysadmin;
``get_site_user`` creates it on first use. JWT tokens are signed with the
SECRET_KEY all CKAN containers share, so the token is valid in all of them.

Usage: python3 site_user_token.py CKAN_INI [TOKEN_NAME]
"""
import sys


def mint(ini_path, token_name):
    """Return a fresh API token for the site user."""
    import ckan.plugins.toolkit as tk
    from ckan.cli import load_config
    from ckan.config.middleware import make_app

    app = make_app(load_config(ini_path))
    with app._wsgi_app.test_request_context():
        site_user = tk.get_action('get_site_user')({'ignore_auth': True}, {})
        result = tk.get_action('api_token_create')(
            {'user': site_user['name'], 'ignore_auth': True},
            {'user': site_user['name'], 'name': token_name},
        )
    return result['token']


def main(argv):
    if len(argv) not in (2, 3):
        sys.stderr.write('usage: site_user_token.py CKAN_INI [TOKEN_NAME]\n')
        return 2
    token = mint(argv[1], argv[2] if len(argv) == 3 else 'xloader')
    sys.stdout.write(token + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
