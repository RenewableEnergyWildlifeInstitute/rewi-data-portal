# encoding: utf-8
"""Auth functions of ``rewi_dcat``.

``dcat_dataset_show`` is chained so that ``/dataset/<id>.{ttl,jsonld,rdf}``
(and content negotiation on ``/dataset/<id>``) never serialises a PRIVATE
dataset, not even for its own organization or a sysadmin: private data is
not published, and a DCAT document is a publication (architecture.md E15).
Members keep the HTML page and the API.
"""
import ckan.plugins.toolkit as tk
from ckan import model

PRIVATE_MESSAGE = 'Private datasets are not published as DCAT.'


def _is_private(id_or_name):
    pkg = model.Package.get(id_or_name) if id_or_name else None
    if pkg is None:
        return False  # package_show reports the missing dataset
    return bool(pkg.private) or \
        pkg.extras.get('rewi_access_tier') == 'private'


@tk.chained_auth_function
@tk.auth_allow_anonymous_access
@tk.auth_sysadmins_check
def dcat_dataset_show(next_auth, context, data_dict):
    if _is_private((data_dict or {}).get('id')):
        return {'success': False, 'msg': PRIVATE_MESSAGE}
    return next_auth(context, data_dict)


@tk.auth_allow_anonymous_access
def rewi_crosswalk_show(context, data_dict):
    """Whoever may see the record may see its crosswalk; each match is
    checked again with package_show by the action."""
    tk.check_access('package_show', context, data_dict)
    return {'success': True}


def rewi_external_identifier_upsert(context, data_dict):
    """Sysadmins only (they bypass this function); the harvester calls the
    action with ignore_auth."""
    return {'success': False,
            'msg': 'Only sysadmins may write Warehouse identifiers.'}
