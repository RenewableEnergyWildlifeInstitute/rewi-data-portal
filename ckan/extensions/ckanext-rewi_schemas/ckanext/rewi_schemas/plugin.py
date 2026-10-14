# encoding: utf-8
"""Validation-template picker for the REWI Research Database.

Resources choose an approved Frictionless Table Schema by name rather than
uploading their own. The chosen template is resolved to its JSON descriptor and
written into the resource's ``schema`` field, that is the field
ckanext-validation actually reads -- it skips validating any resource whose ``schema`` is
empty, in both sync and async mode.
"""
import json
import logging
import os

import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

log = logging.getLogger(__name__)

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), 'validation_templates')

#: Resource field holding the chosen template key. The resolved descriptor
#: lands in ``schema``; this field only ever stores the key, so the form can
#: re-select it when a resource is edited.
TEMPLATE_FIELD = 'validation_template'


def _template_path(key):
    """Absolute path for a template key, or None if it does not resolve.

    Normalises before comparing directories so that a key containing path
    separators or ``..`` cannot escape TEMPLATE_DIR.
    """
    if not key:
        return None
    path = os.path.normpath(os.path.join(TEMPLATE_DIR, '{}.json'.format(key)))
    if os.path.dirname(path) != os.path.normpath(TEMPLATE_DIR):
        return None
    return path if os.path.isfile(path) else None


def load_templates():
    """Return an ordered {key: descriptor} mapping of every template on disk.

    A malformed file is logged and skipped rather than raised, so one bad
    template cannot take the resource form down with it.
    """
    templates = {}
    if not os.path.isdir(TEMPLATE_DIR):
        log.warning('No validation template directory at %s', TEMPLATE_DIR)
        return templates

    for filename in sorted(os.listdir(TEMPLATE_DIR)):
        if not filename.endswith('.json'):
            continue
        key = filename[:-len('.json')]
        try:
            with open(os.path.join(TEMPLATE_DIR, filename)) as template_file:
                templates[key] = json.load(template_file)
        except (ValueError, IOError) as exc:
            log.error('Skipping invalid validation template %s: %s',
                      filename, exc)
    return templates


def rewi_validation_template_choices(field):
    """Choices for the resource-form dropdown.

    Read from disk per call rather than cached at startup, so adding a template
    means dropping a file in validation_templates/.
    """
    return [
        {'value': key, 'label': descriptor.get('title', key)} #Display in form based on title attr
        for key, descriptor in load_templates().items()
    ]


class RewiSchemasPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IResourceController, inherit=True)

    # ITemplateHelpers

    def get_helpers(self):
        return {
            'rewi_validation_template_choices':
                rewi_validation_template_choices,
        }

    # IResourceController

    def before_resource_create(self, context, resource):
        self._apply_template(resource)

    def before_resource_update(self, context, current, resource):
        self._apply_template(resource)

    def _apply_template(self, resource):
        """Materialise the chosen template into ``schema``.

        Runs before the resource is saved, so ckanext-validation sees a
        populated ``schema`` whichever order the two plugins' hooks fire in.
        """
        # Absent key means this call is not touching the template (e.g. a
        # partial API update), so leave any existing schema alone. An empty
        # string means the user actively cleared the dropdown.
        if TEMPLATE_FIELD not in resource:
            return

        key = resource.get(TEMPLATE_FIELD)
        if not key:
            resource['schema'] = ''
            return

        path = _template_path(key)
        if path is None:
            raise tk.ValidationError({
                TEMPLATE_FIELD: [
                    'Unknown validation template: {}'.format(key)],
            })

        with open(path) as template_file:
            # Stored as text; resource_schema_validator parses it, runs
            # tableschema.validate() over it and re-serialises.
            resource['schema'] = template_file.read()
