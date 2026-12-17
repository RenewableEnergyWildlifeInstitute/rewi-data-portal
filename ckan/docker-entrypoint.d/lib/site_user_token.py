"""Mint, or check, the API token CKAN's site user lends to ckanext-xloader.

xloader 2.x refuses to submit jobs until ``ckanext.xloader.api_token`` is set
("NOT_SET, please provide valid api token"), and the token can only be minted
once the database exists, so it cannot be baked into the image or passed in
as an env var at first boot. 10-rewi-config.sh therefore calls this from the
migrating ``ckan`` container, stores the token on the shared ckan_storage
volume and writes it into every container's ckan.ini.

The site user (named after ``ckan.site_id``) is CKAN's internal sysadmin;
``get_site_user`` creates it on first use. JWT tokens are signed with the
SECRET_KEY all CKAN containers share, so the token is valid in all of them,
until that key changes. Then CKAN can no longer decode the stored token,
every xloader callback is redirected to the login page and every load
fails, so the ``ckan`` container checks the stored token at each start and
mints a new one when the check fails.

Usage:
    python3 site_user_token.py CKAN_INI [TOKEN_NAME]
        Print a new token named TOKEN_NAME (default xloader) and revoke the
        site user's older tokens with that name.
    python3 site_user_token.py CKAN_INI --check < TOKEN_FILE
        Exit 0 if the token on the first line of stdin still authenticates
        as the site user, EXIT_INVALID if it does not. Any other failure
        (CKAN not loadable, database down) exits with another non-zero
        status, so the caller can tell "invalid" from "could not check".
"""
import sys

EXIT_INVALID = 3


def _site_user_context(ini_path):
    """Return (app, toolkit) with CKAN loaded from ``ini_path``."""
    import ckan.plugins.toolkit as tk
    from ckan.cli import load_config
    from ckan.config.middleware import make_app

    return make_app(load_config(ini_path)), tk


def mint(ini_path, token_name):
    """Return a fresh API token for the site user.

    Older site-user tokens with the same name are revoked, so rotating the
    token leaves exactly one behind.
    """
    from ckan.lib import api_token

    app, tk = _site_user_context(ini_path)
    with app._wsgi_app.test_request_context():
        site_user = tk.get_action('get_site_user')({'ignore_auth': True}, {})
        context = {'user': site_user['name'], 'ignore_auth': True}
        result = tk.get_action('api_token_create')(
            dict(context), {'user': site_user['name'], 'name': token_name},
        )
        new_jti = (api_token.decode(result['token']) or {}).get('jti')
        existing = tk.get_action('api_token_list')(
            dict(context), {'user_id': site_user['name']},
        )
        for old in existing:
            if old['name'] == token_name and old['id'] != new_jti:
                tk.get_action('api_token_revoke')(dict(context), {'jti': old['id']})
    return result['token']


def is_valid(ini_path, token):
    """True if ``token`` decodes, is not revoked and belongs to the site user."""
    from ckan.lib import api_token

    app, tk = _site_user_context(ini_path)
    with app._wsgi_app.test_request_context():
        site_user = tk.get_action('get_site_user')({'ignore_auth': True}, {})
        owner = api_token.get_user_from_token(token, update_access_time=False)
        return owner is not None and owner.name == site_user['name']


def main(argv):
    if len(argv) == 3 and argv[2] == '--check':
        token = sys.stdin.readline().strip()
        if not token:
            return EXIT_INVALID
        return 0 if is_valid(argv[1], token) else EXIT_INVALID
    if len(argv) not in (2, 3):
        sys.stderr.write(
            'usage: site_user_token.py CKAN_INI [TOKEN_NAME | --check]\n')
        return 2
    token = mint(argv[1], argv[2] if len(argv) == 3 else 'xloader')
    sys.stdout.write(token + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
