"""Tier, type and validation badges (R7, R9, R21).

These are plain functions over markupsafe so they can be unit-tested without
a CKAN app and reused by any template, including the unified search cards
that component ``research`` renders. They return ``Markup`` so templates can
print them without ``|safe``; every value that came from a dataset is escaped
before it reaches the markup.

The badge vocabulary is a table rather than code so a new tier or validation
state is a one-line change, and so the tests can enumerate it.
"""
from markupsafe import Markup, escape

#: ``rewi_access_tier`` value -> (label, modifier). The labels are the
#: names used in the data-sharing terms and the docs (client decision
#: 2026-12-14): Public, Restricted Access, Private. The stylesheet keeps
#: them in this case (``.rewi-badge--tier`` has no upper-casing).
TIER_BADGES = {
    'public': ('Public', 'public'),
    'meta_only': ('Restricted Access', 'meta-only'),
    'private': ('Private', 'private'),
}

#: Tooltips explaining each tier in one line, shown on hover and read out by
#: screen readers through ``title``.
TIER_DESCRIPTIONS = {
    'public': 'Metadata and data are open to everyone under CC BY-SA 4.0',
    'meta_only': 'Owner-managed: metadata is public; data is available on '
                 'request to the owning organization',
    'private': 'Hidden: visible only to members of the owning '
               'organization',
}

#: CKAN ``dataset_type`` -> (label, modifier).
TYPE_BADGES = {
    'dataset': ('DATASET', 'dataset'),
    'project': ('PROJECT', 'project'),
    'paper': ('PAPER', 'paper'),
}

#: ``rewi_package_validation_status`` -> (label, modifier). A validated
#: dataset gets a green VALIDATED badge (user request, 2026-12-15), so a
#: card says positively that its files passed the checks.
VALIDATION_BADGES = {
    'success': ('VALIDATED', 'success'),
    'unvalidated': ('UNVALIDATED', 'unvalidated'),
    'pending': ('VALIDATING', 'pending'),
    'failure': ('VALIDATION FAILED', 'failure'),
}

#: The pseudo package type from architecture.md section 4.6. A dataset of
#: this type is unvalidated whatever its computed status says, because the
#: status is computed asynchronously and may not be indexed yet.
UNVALIDATED_PACKAGE_TYPE = 'unvalidated'


def _identity(text):
    return text


def _badge(kind, modifier, label, testid, title=None, translate=_identity):
    """Render one badge ``<span>``.

    ``kind`` and ``modifier`` only ever come from the tables above, but they
    are escaped anyway so a future table edit cannot inject markup.
    """
    title_attr = ''
    if title:
        title_attr = f' title="{escape(translate(title))}"'
    return Markup(
        '<span class="rewi-badge rewi-badge--{kind} rewi-badge--{kind}-{mod}"'
        ' data-testid="{testid}"{title}>{label}</span>'
    ).format(
        kind=Markup(escape(kind)),
        mod=Markup(escape(modifier)),
        testid=Markup(escape(testid)),
        title=Markup(title_attr),
        label=translate(label),
    )


def _normalise(value):
    """Lower-case, trimmed string form of a schema value, or ''."""
    if value is None:
        return ''
    return str(value).strip().lower()


def tier_badge(tier, translate=_identity):
    """Badge for an access tier, or empty Markup for an unknown/blank tier.

    An unknown value renders nothing rather than raising, because search
    results can include harvested records indexed before the tier field
    existed and one odd record must not break a results page.
    """
    key = _normalise(tier).replace('-', '_')
    if key not in TIER_BADGES:
        return Markup('')
    label, modifier = TIER_BADGES[key]
    return _badge('tier', modifier, label, 'badge-tier',
                  title=TIER_DESCRIPTIONS.get(key), translate=translate)


def type_badge(dataset_type, package_type=None, validation_status=None,
               translate=_identity):
    """Type badge plus, when relevant, a validation badge.

    ``dataset_type`` is CKAN's ``type`` (dataset/project/paper).
    ``package_type`` is ``rewi_package_type``; the ``unvalidated`` pseudo-type
    forces the UNVALIDATED badge (R9). ``validation_status`` is
    ``rewi_package_validation_status``.

    Projects and papers carry no package validation, so only datasets get a
    validation badge.
    """
    type_key = _normalise(dataset_type) or 'dataset'
    parts = []
    if type_key in TYPE_BADGES:
        label, modifier = TYPE_BADGES[type_key]
        parts.append(_badge('type', modifier, label, 'badge-type',
                            translate=translate))

    if type_key == 'dataset':
        status = _normalise(validation_status)
        if _normalise(package_type) == UNVALIDATED_PACKAGE_TYPE:
            status = 'unvalidated'
        if status in VALIDATION_BADGES:
            label, modifier = VALIDATION_BADGES[status]
            parts.append(_badge('validation', modifier, label,
                                'badge-validation', translate=translate))

    return Markup('').join(parts)


def embargo_badge(until, translate=_identity):
    """"Embargoed until <date>" for a dataset under embargo (architecture.md
    6.7); empty Markup when there is no embargo in force. ``until`` is
    ``rewi_embargo_until`` (an ISO date); the embargo ends at 00:00 UTC on
    it, so a date that has come renders nothing."""
    from ckanext.rewi_schemas.access import embargo
    if not embargo.is_embargoed(until):
        return Markup('')
    date = embargo.as_date(until).isoformat()
    label = translate('Embargoed until {date}').format(date=date)
    title = translate('Files are held back until {date} (00:00 UTC). The '
                      'organization, people granted access and the project '
                      'team can download them.').format(date=date)
    return Markup(
        '<span class="rewi-badge rewi-badge--embargo" '
        'data-testid="badge-embargo" title="{title}">{label}</span>'
    ).format(title=title, label=label)
