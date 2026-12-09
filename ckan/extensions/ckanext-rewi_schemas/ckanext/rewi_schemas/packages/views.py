# encoding: utf-8
"""Pages for package types and the data-package import form.

- ``/package-types``: every accepted format, so uploaders can choose (R32);
- ``/package-types/<key>``: the type's README, roles and schemas;
- ``/package-types/<key>/schemas/<role>.json``: a role's Table Schema;
- ``/package-types/<key>/example.zip``: the shipped example package;
- ``/package-types/<key>/workbooks/<name>``: an Excel data-entry workbook;
- ``/dataset/<id>/import-package``: upload a datapackage.json or .zip;
- ``/dataset/<id>/package-validation``: the latest package-level report.

Every lookup goes through the registry; no URL segment is ever used as a
filesystem path.
"""
import io
import json
import os
import zipfile

from flask import Blueprint, Response, request

from ckan.plugins import toolkit

from ckanext.rewi_schemas import registry

package_types = Blueprint('rewi_package_types', __name__)


def _type_or_404(key):
    ptype = registry.get_type(key)
    if ptype is None:
        toolkit.abort(404, toolkit._('Package type not found'))
    return ptype



def _viewer_is_sysadmin() -> bool:
    return bool(getattr(toolkit.current_user, 'sysadmin', False))

@package_types.route('/package-types')
def index():
    show_unlisted = _viewer_is_sysadmin()
    types = [registry.get_type(key) for key in registry.type_keys()]
    types = [t for t in types if t.listed or show_unlisted]
    types.sort(key=lambda t: t.title)
    return toolkit.render('rewi/package_types/index.html', {
        'package_types': types,
    })


@package_types.route('/package-types/<key>')
def read(key):
    ptype = _type_or_404(key)
    return toolkit.render('rewi/package_types/read.html', {
        'package_type': ptype,
        'readme': ptype.readme(),
        'has_example': os.path.isdir(ptype.example_dir),
    })


@package_types.route('/package-types/<key>/schemas/<role>.json')
def schema(key, role):
    ptype = _type_or_404(key)
    spec = ptype.resources.get(role)
    if spec is None:
        toolkit.abort(404, toolkit._('Role not found'))
    return Response(spec.descriptor_text(), mimetype='application/json')


@package_types.route('/package-types/<key>/example.zip')
def example(key):
    ptype = _type_or_404(key)
    if not os.path.isdir(ptype.example_dir):
        toolkit.abort(404, toolkit._('This type has no example'))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(os.listdir(ptype.example_dir)):
            path = os.path.join(ptype.example_dir, name)
            if not os.path.isfile(path):
                continue
            if name == 'datapackage.json':
                archive.writestr(name, _portable_descriptor(ptype, path))
            else:
                archive.write(path, name)
    return Response(
        buffer.getvalue(), mimetype='application/zip',
        headers={'Content-Disposition':
                 'attachment; filename="{}-example.zip"'.format(ptype.key)})


XLSX_MIMETYPE = ('application/vnd.openxmlformats-officedocument.'
                 'spreadsheetml.sheet')


@package_types.route('/package-types/<key>/workbooks/<name>')
def workbook(key, name):
    """One of the type's Excel workbooks. ``name`` is only compared with
    the registry's listing, never joined onto a path as given."""
    ptype = _type_or_404(key)
    if name not in {book['name'] for book in ptype.workbooks()}:
        toolkit.abort(404, toolkit._('Workbook not found'))
    with open(os.path.join(ptype.workbooks_dir, name), 'rb') as fh:
        data = fh.read()
    return Response(data, mimetype=XLSX_MIMETYPE, headers={
        'Content-Disposition': 'attachment; filename="{}"'.format(name)})


def _portable_descriptor(ptype, path):
    """The shipped example descriptors point at ../schemas/ for CI; in the
    download, replace those with canonical URLs or inline schemas so the zip
    stands alone and can be fed straight back into the import form."""
    with open(path, encoding='utf-8') as fh:
        descriptor = json.load(fh)
    for res in descriptor.get('resources', []):
        spec = ptype.resources.get(res.get('name'))
        if spec is not None and isinstance(res.get('schema'), str) \
                and not res['schema'].startswith('http'):
            res['schema'] = spec.schema_url or spec.descriptor()
    return json.dumps(descriptor, indent=2)


#: Dataset form labels of the fields an import may fill.
FIELD_LABELS = {'temporal_start': 'data collected from',
                'temporal_end': 'data collected to',
                'rewi_facilities': 'facilities', 'rewi_taxa': 'taxa',
                'rewi_states': 'US states'}


def import_package(id):
    context = {'user': toolkit.g.user, 'auth_user_obj': toolkit.g.userobj}
    try:
        toolkit.check_access('rewi_package_import', context, {'id': id})
        pkg = toolkit.get_action('package_show')(context, {'id': id})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._('Not authorized to import into '
                                            'this dataset'))
    except toolkit.ObjectNotFound:
        return toolkit.abort(404, toolkit._('Dataset not found'))

    errors, result = {}, None
    if request.method == 'POST':
        try:
            result = toolkit.get_action('rewi_package_import')(context, {
                'id': pkg['id'],
                'package_type': request.form.get('package_type') or None,
                'upload': request.files.get('upload'),
            })
        except toolkit.ValidationError as exc:
            errors = exc.error_dict
        else:
            toolkit.h.flash_success(toolkit._(
                'Imported {} files. Package validation will run once each '
                'file has been checked.').format(len(result['resources'])))
            if result.get('filled'):
                toolkit.h.flash_notice(toolkit._(
                    'Filled from your data: {}. Check them on the dataset '
                    'page; anything you change stays as you set it.').format(
                        ', '.join(FIELD_LABELS.get(f, f)
                                  for f in result['filled'])))
            for warning in result['warnings']:
                toolkit.h.flash_notice(warning)
            return toolkit.redirect_to('{}.read'.format(pkg['type']),
                                       id=pkg['name'])
    return toolkit.render('rewi/package_import.html', {
        'pkg_dict': pkg,
        'errors': errors,
        'package_type_options': [
            {'value': c['value'], 'text': c['label']}
            for c in registry.type_choices(
                include_unlisted=_viewer_is_sysadmin(),
                keep=(pkg.get('rewi_package_type') or None))
            if c['value'] != registry.UNVALIDATED],
    })


package_import = Blueprint('rewi_package_import', __name__)
package_import.add_url_rule('/dataset/<id>/import-package',
                            view_func=import_package,
                            methods=['GET', 'POST'])


def package_validation(id):
    """Latest package-level report. Goes through the action, so the auth
    chain component access adds (reports contain cell values) applies."""
    context = {'user': toolkit.g.user, 'auth_user_obj': toolkit.g.userobj}
    try:
        pkg = toolkit.get_action('package_show')(context, {'id': id})
        result = toolkit.get_action('rewi_package_validation_show')(
            context, {'id': pkg['id'], 'history': True})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, toolkit._(
            'Not authorized to see this validation report'))
    except toolkit.ObjectNotFound:
        return toolkit.abort(404, toolkit._('Dataset not found'))
    return toolkit.render('rewi/package_validation.html', {
        'pkg_dict': pkg,
        'pkg': pkg,
        'result': result,
        'package_type': registry.get_type(pkg.get('rewi_package_type')),
    })


package_import.add_url_rule('/dataset/<id>/package-validation',
                            view_func=package_validation)


def get_blueprints():
    return [package_types, package_import]
