# encoding: utf-8
"""The R3 facility dossier, read through wh_dossier (architecture.md 1.5).

wh_dossier may only EXECUTE ``core.facility_dossier`` and
``core.facility_dossier_detail``; everything here goes through those two
SECURITY DEFINER functions, with the 30 s statement timeout the role and
the engine both set. The web process never holds wh_analyst credentials.
"""
from typing import Any, Dict, List, Optional

import sqlalchemy as sa

#: Measures in the order the dossier SQL returns them, with labels.
MEASURES = (
    ('camtrap_observations', 'Camera-trap observations'),
    ('camtrap_deployment_days', 'Camera-trap deployment-days'),
    ('gps_fixes', 'GPS fixes'),
    ('characteristic_versions', 'Facility characteristic versions'),
    ('operations_events', 'Operations events'),
    ('plot_surveys', 'Plot surveys'),
    ('plot_person_hours', 'Plot survey person-hours'),
    ('plot_observations', 'Plot survey observations'),
    ('papers', 'Papers'),
    ('unvalidated_blobs', 'Unvalidated files'),
)
#: Domains facility_dossier_detail accepts (each measure, plus these).
DOMAINS = tuple(m for m, _ in MEASURES) + (
    'facility', 'camtrap_deployments', 'tag_deployments',
    'infrastructure_units', 'sampling_locations')


def counts(conn, facility_code: str) -> Optional[List[Dict[str, Any]]]:
    """[{measure, label, value}], or None when no facility has the code."""
    rows = conn.execute(sa.text(
        'SELECT measure, value FROM core.facility_dossier(CAST(:c AS text))'),
        {'c': facility_code}).fetchall()
    if not rows:
        return None
    values = {measure: value for measure, value in rows}
    labels = dict(MEASURES)
    return [{'measure': measure, 'label': labels.get(measure, measure),
             'value': _number(values.get(measure))}
            for measure in [m for m, _ in MEASURES] + sorted(
                set(values) - set(labels))]


def detail(conn, facility_code: str, domain: str, limit: int = 200
           ) -> List[Dict[str, Any]]:
    if domain not in DOMAINS:
        raise ValueError('Unknown dossier domain {}'.format(domain))
    rows = conn.execute(sa.text(
        'SELECT d FROM core.facility_dossier_detail(CAST(:c AS text), :d, '
        ':n) AS d'), {'c': facility_code, 'd': domain, 'n': int(limit)})
    return [row[0] for row in rows]


def _number(value: Any):
    if value is None:
        return 0
    as_float = float(value)
    return int(as_float) if as_float.is_integer() else round(as_float, 2)
