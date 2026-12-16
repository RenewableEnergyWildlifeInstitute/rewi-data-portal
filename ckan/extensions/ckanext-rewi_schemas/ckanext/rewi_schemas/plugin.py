# encoding: utf-8
"""Data-package types for the REWI unified wildlife data portal.

Uploaders pick a data-package type for each dataset and a role for each
file (R32). The role resolves, through the package-type registry, to an
approved Frictionless Table Schema that is written into the resource's
``schema`` field -- the field ckanext-validation actually reads; it skips
any resource whose ``schema`` is empty, in both sync and async mode. Once
every file has passed, the files are validated together as one Data Package
(foreign keys, required resources, profile) on the ``evidence`` queue.

The reserved type ``unvalidated`` accepts any file (R8). Such files carry a
warning (R9) and are kept out of every table: no schema, no resource
validation, no xloader, no Warehouse load (R10).

The original template-picker contract still holds (architecture.md 0.2):
an absent ``validation_template`` leaves ``schema`` alone, an empty one
sets ``schema = ''``, an unknown one raises ``ValidationError``, and keys
are resolved only by registry lookup, so they cannot traverse the
filesystem.
"""
import json
import logging
import mimetypes
from typing import Any, Dict, Optional

import ckan.model as model
import ckan.plugins as plugins
import ckan.plugins.toolkit as tk
from ckan.lib.helpers import unified_resource_format

from ckanext.rewi_schemas import helpers, registry, validators
from ckanext.rewi_schemas.packages import actions, cli, jobs, views
from ckanext.rewi_schemas.packages.fingerprint import compute_fingerprint

try:  # ckanext-validation (qld-gov-au fork @ ea14c1cbab50)
    from ckanext.validation.interfaces import IDataValidation
except ImportError:  # pragma: no cover - always installed in the image
    IDataValidation = None

try:  # ckanext-xloader 2.6.0
    from ckanext.xloader.interfaces import IXloader
except ImportError:  # pragma: no cover
    IXloader = None

log = logging.getLogger(__name__)

#: Resource field holding the chosen template key. The resolved descriptor
#: lands in ``schema``; this field only ever stores the key, so the form can
#: re-select it when a resource is edited.
TEMPLATE_FIELD = 'validation_template'
ROLE_FIELD = 'rewi_resource_role'

SYNC_MAX_BYTES_OPTION = 'rewi.validation.sync_max_bytes'


def package_type_of(package_id: Optional[str]) -> Optional[str]:
    """``rewi_package_type`` of a dataset, read straight from the model.

    Hooks run mid-action, so the database row (plus this session's pending
    changes) is the reliable source; package_show could hit the search
    index cache.
    """
    if not package_id:
        return None
    pkg = model.Package.get(package_id)
    if pkg is None:
        return None
    return pkg.extras.get('rewi_package_type') or None


def guess_format(filename: str) -> Optional[str]:
    """CKAN's format name for a file name, e.g. "CSV", or None.

    The MIME type first, as CKAN's if_empty_guess_format does. Then the
    extension, which unified_resource_format knows even where the image's
    mimetypes table does not (``.xlsx`` in ckan-base); an extension it
    does not know comes back unchanged and is not used.
    """
    mimetype, _encoding = mimetypes.guess_type(filename)
    if mimetype:
        return unified_resource_format(mimetype)
    extension = filename.rpartition('.')[2] if '.' in filename else ''
    if not extension:
        return None
    known = unified_resource_format(extension)
    return known if known != extension else None


def is_blob(resource: Dict[str, Any], type_key: Optional[str]) -> bool:
    """Files that are stored but never validated, previewed or loaded."""
    return (type_key == registry.UNVALIDATED
            or resource.get(ROLE_FIELD) in registry.BLOB_ROLES)


def _upload_size(upload: Any) -> Optional[int]:
    """Size of an uploaded file object without consuming it."""
    stream = getattr(upload, 'stream', None) or getattr(upload, 'file', None)
    if stream is None:
        return None
    try:
        position = stream.tell()
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(position)
        return size
    except (AttributeError, OSError, ValueError):
        length = getattr(upload, 'content_length', None)
        return int(length) if length else None


def resource_size(resource: Dict[str, Any]) -> Optional[int]:
    """Bytes of the file behind a resource dict, if knowable.

    Before CKAN's uploader runs only the upload object exists; afterwards
    ``size`` is set. Both are consulted so the before- and after-hooks of
    ckanext-validation reach the same sync/async decision.
    """
    upload = resource.get('upload')
    if upload not in (None, ''):
        size = _upload_size(upload)
        if size is not None:
            return size
    try:
        size = resource.get('size')
        return int(size) if size not in (None, '') else None
    except (TypeError, ValueError):
        return None


def same_schema(stored: Any, descriptor_text: str) -> bool:
    """True when a stored ``schema`` (dict from package_show, or text)
    is the same Table Schema as ``descriptor_text``."""
    if stored in (None, ''):
        return False
    try:
        parsed = json.loads(stored) if isinstance(stored, str) else stored
        return parsed == json.loads(descriptor_text)
    except (TypeError, ValueError):
        return False


def sync_threshold(type_key: Optional[str]) -> int:
    fallback = tk.config.get(SYNC_MAX_BYTES_OPTION) or \
        registry.DEFAULT_SYNC_MAX_BYTES
    return registry.sync_max_bytes(registry.get_type(type_key), fallback)


def validation_mode(context: Dict[str, Any], resource: Dict[str, Any]) -> str:
    """'sync' for files up to the type's sync_validation_max_bytes, so the
    uploader sees errors on the form (R11); 'async' for larger files, links
    of unknown size and data-package imports (which must not fail half-way
    through)."""
    if context.get('rewi_import'):
        return 'async'
    size = resource_size(resource)
    if size is None:
        return 'async'
    type_key = package_type_of(resource.get('package_id'))
    return 'sync' if size <= sync_threshold(type_key) else 'async'


class RewiSchemasPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IConfigurable)
    plugins.implements(plugins.IConfigDeclaration)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IValidators)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IClick)
    plugins.implements(plugins.IResourceController, inherit=True)
    plugins.implements(plugins.IPackageController, inherit=True)
    if IDataValidation is not None:
        plugins.implements(IDataValidation, inherit=True)
    if IXloader is not None:
        plugins.implements(IXloader, inherit=True)

    # IConfigurer

    def update_config(self, config_):
        tk.add_template_directory(config_, 'templates')
        tk.add_resource('packages/assets', 'rewi_packages')

    # IConfigurable

    def configure(self, config_):
        """Load the registry once every plugin is loaded, so types from
        IRewiPackageType implementers are included and a broken type is
        logged at startup rather than on the first upload. Failure here is
        logged, never raised: CKAN must start even if a type is bad."""
        try:
            registry.load_registry()
        except Exception:
            log.exception('Package-type registry failed to load')

    # IConfigDeclaration

    def declare_config_options(self, declaration, key):
        declaration.annotate('REWI data-package types (rewi_schemas)')
        types = key.rewi.package_types
        declaration.declare_list(types.extra_paths, []).set_description(
            'Extra directories holding package_type.yaml folders '
            '(space-separated). Loaded after the built-in types.')
        validation = key.rewi.validation
        declaration.declare_int(validation.sync_max_bytes,
                                registry.DEFAULT_SYNC_MAX_BYTES
                                ).set_description(
            'Files up to this size validate synchronously when the type sets '
            'no sync_validation_max_bytes; larger files validate in the '
            'background.')
        declaration.declare_int(validation.pending_retry_seconds, 15
                                ).set_description(
            'Seconds the package validation job waits before re-checking '
            'resources whose own validation is still running.')
        declaration.declare_int(validation.pending_max_attempts, 40
                                ).set_description(
            'How many times the package validation job re-checks pending '
            'resources before giving up until the next change.')
        declaration.declare_int(validation.package_job_timeout, 1800
                                ).set_description(
            'rq timeout (seconds) for one package validation job.')
        declaration.declare_int(validation.package_limit_errors, 1000
                                ).set_description(
            'frictionless limit_errors for package validation.')
        declaration.declare_int(key.rewi.package_import.max_bytes,
                                1073741824).set_description(
            'Largest datapackage.json or .zip (uncompressed) accepted by '
            'rewi_package_import.')

    # ITemplateHelpers

    def get_helpers(self):
        return helpers.get_helpers()

    # IValidators

    def get_validators(self):
        return validators.get_validators()

    # IActions / IAuthFunctions

    def get_actions(self):
        return actions.get_actions()

    def get_auth_functions(self):
        return actions.get_auth_functions()

    # IBlueprint

    def get_blueprint(self):
        return views.get_blueprints()

    # IClick

    def get_commands(self):
        return cli.get_commands()

    # IResourceController

    def before_resource_create(self, context, resource):
        self._prepare_for_validation(resource)
        self._default_template(resource)
        self._apply_template(resource)

    def before_resource_update(self, context, current, resource):
        self._prepare_for_validation(resource)
        self._apply_template(resource, current)

    def _prepare_for_validation(self, resource):
        """Make ckanext-validation (listed after rewi_schemas) validate a
        new upload itself, before the file is stored.

        ``package_id`` becomes the dataset's id. The resource form sends
        whatever the URL held, and "Add data" goes to
        /dataset/<name>/resource/new. The fork locks the
        after_dataset_update hook under this ``package_id`` but looks the
        lock up under the dataset's id: with a name the lock is missed,
        and the hook validates the stored path of a file that is only
        written after package_update, so the upload fails with
        "No such file or directory".

        An empty ``format`` is guessed from the uploaded file's name, as
        CKAN's if_empty_guess_format would do on create, but only after
        ckanext-validation's before-hook has skipped the file for having
        no format.
        """
        reference = resource.get('package_id')
        package = model.Package.get(reference) if reference else None
        if package is not None:
            resource['package_id'] = package.id
        upload = resource.get('upload')
        filename = getattr(upload, 'filename', None)
        if resource.get('format') or not filename:
            return
        guessed = guess_format(filename)
        if guessed:
            resource['format'] = guessed

    def after_resource_create(self, context, resource):
        self._maybe_enqueue(context, resource.get('package_id'))

    def after_resource_update(self, context, resource):
        self._maybe_enqueue(context, resource.get('package_id'))

    def after_resource_delete(self, context, resources):
        # Called before the commit with the remaining resources (possibly
        # none), so the package id comes from the deleted resource's row.
        package_id = None
        for res in resources or []:
            package_id = res.get('package_id')
            break
        if package_id is None:
            package_id = context.pop('_rewi_deleting_package_id', None)
        self._maybe_enqueue(context, package_id, defer=True)

    def before_resource_delete(self, context, resource, resources):
        res = model.Resource.get(resource.get('id'))
        if res is not None:
            context['_rewi_deleting_package_id'] = res.package_id

    def _default_template(self, resource):
        """Give a new file sent without a role the role its file name names.

        Only when ``validation_template`` is absent altogether (an API or
        script call; the form always sends the field, empty or not) and no
        ``schema`` was supplied, and only for a unique match whose format
        the role accepts (registry.default_role). Anything else is left to
        _apply_template unchanged.
        """
        if TEMPLATE_FIELD in resource or resource.get('schema'):
            return
        type_key = package_type_of(resource.get('package_id'))
        if not type_key or type_key == registry.UNVALIDATED:
            return
        ptype = registry.get_type(type_key)
        # CKAN's uploader turns an upload's file name into ``url`` only
        # after this hook, so an API upload sent without a url names its
        # file through the upload object.
        url = resource.get('url') or getattr(resource.get('upload'),
                                             'filename', None)
        role = registry.default_role(ptype, url=url,
                                     name=resource.get('name'),
                                     fmt=resource.get('format'))
        if role is not None:
            resource[TEMPLATE_FIELD] = ptype.template_key(role)

    def _apply_template(self, resource, current=None):
        """Materialise the chosen template into ``schema`` and the role.

        Runs before the resource is saved, so ckanext-validation (listed
        after rewi_schemas) sees a populated ``schema``. ``current`` is the
        stored resource on update: when its schema already is the template's
        descriptor it is kept as is, so ckanext-validation does not mistake
        a metadata-only edit for a schema change and re-validate the file.
        """
        type_key = package_type_of(resource.get('package_id'))
        if type_key == registry.UNVALIDATED:
            # R10: blob only, whatever the client sent.
            resource['schema'] = ''
            resource[ROLE_FIELD] = registry.BLOB
            if TEMPLATE_FIELD in resource:
                resource[TEMPLATE_FIELD] = ''
            return

        # Absent key means this call is not touching the template (e.g. a
        # partial API update), so leave any existing schema alone. An empty
        # string means the user actively cleared the dropdown.
        if TEMPLATE_FIELD not in resource:
            return

        key = resource.get(TEMPLATE_FIELD)
        if not key or key == registry.SUPPLEMENTARY:
            ptype = registry.get_type(type_key)
            if ptype is not None and not ptype.supplementary_allowed:
                raise tk.ValidationError({TEMPLATE_FIELD: [
                    '{} does not accept supplementary files.'.format(
                        ptype.title)]})
            resource['schema'] = ''
            resource[ROLE_FIELD] = registry.SUPPLEMENTARY
            return

        try:
            ptype, role, descriptor_text = registry.resolve_template(key)
        except registry.UnknownTemplateError:
            raise tk.ValidationError({
                TEMPLATE_FIELD: [
                    'Unknown validation template: {}'.format(key)],
            }) from None

        if type_key and ptype.key != type_key:
            raise tk.ValidationError({TEMPLATE_FIELD: [
                'Template {} belongs to {}, but this dataset is {}.'.format(
                    key, ptype.title,
                    getattr(registry.get_type(type_key), 'title', type_key))]})

        allowed = ptype.resources[role].formats
        fmt = (resource.get('format') or '').strip().lower()
        if fmt and fmt not in allowed:
            raise tk.ValidationError({'format': [
                'Role "{}" accepts {} files, not {}.'.format(
                    role, ', '.join(allowed).upper(), fmt.upper())]})

        # Stored as text; resource_schema_validator parses it, runs
        # tableschema.validate() over it and re-serialises.
        if current is not None and same_schema(current.get('schema'),
                                               descriptor_text):
            resource['schema'] = current['schema']
        else:
            resource['schema'] = descriptor_text
        resource[ROLE_FIELD] = role

    def _maybe_enqueue(self, context, package_id, defer=False):
        """Queue package validation when the data fingerprint changed.

        Never lets a queueing problem break the user's save.
        """
        try:
            jobs.maybe_enqueue(context, package_id, defer=defer)
        except Exception:
            log.exception('Package validation not queued for %s', package_id)

    # IPackageController

    def after_dataset_create(self, context, pkg_dict):
        self._maybe_enqueue(context, pkg_dict.get('id'), defer=True)

    def after_dataset_update(self, context, pkg_dict):
        self._maybe_enqueue(context, pkg_dict.get('id'), defer=True)

    def before_dataset_index(self, pkg_dict):
        """Top-level index keys for facets and badges (R9, R16).

        The status is computed rather than copied: a dataset whose data
        changed since its last validation indexes as ``pending`` even before
        the job has written anything.
        """
        type_key = pkg_dict.get('rewi_package_type')
        if not type_key:
            return pkg_dict
        pkg_dict['rewi_package_type'] = type_key
        if type_key == registry.UNVALIDATED:
            pkg_dict['rewi_package_validation_status'] = 'unvalidated'
            return pkg_dict
        pkg_dict['rewi_package_validation_status'] = \
            self._indexed_status(pkg_dict)
        return pkg_dict

    def _indexed_status(self, pkg_dict):
        from ckanext.rewi_schemas.packages import model as pv_model
        stored = pkg_dict.get('rewi_package_validation_status') or 'pending'
        try:
            validated = json.loads(pkg_dict.get('validated_data_dict') or '{}')
            latest = pv_model.latest(pkg_dict['id'])
        except Exception:
            log.debug('Could not compute validation status for %s',
                      pkg_dict.get('id'), exc_info=True)
            return stored
        if latest is None or latest.fingerprint != compute_fingerprint(
                validated):
            return 'pending'
        return latest.status

    # IDataValidation

    def can_validate(self, context, data_dict):
        """No resource validation for blobs (R10), nor when the pipeline
        itself is writing a status (which would re-validate every file)."""
        if context.get('rewi_internal'):
            return False
        type_key = package_type_of(data_dict.get('package_id'))
        return not is_blob(data_dict, type_key)

    def set_create_mode(self, context, data_dict, current_mode):
        return validation_mode(context, data_dict)

    def set_update_mode(self, context, data_dict, current_mode):
        return validation_mode(context, data_dict)

    # IXloader

    def can_upload(self, resource_id):
        """Keep blobs out of the datastore (R10)."""
        resource = model.Resource.get(resource_id)
        if resource is None:
            return True
        type_key = resource.package.extras.get('rewi_package_type') \
            if resource.package else None
        return not is_blob({ROLE_FIELD: (resource.extras or {}).get(
            ROLE_FIELD)}, type_key)
