"""Reference data: covariates.definition and cached boundary files.

- covariates.definition from warehouse/data/predictor_definitions.csv (a copy
  of apps/spatcovext/data/example/predictor_definitions.csv: the covariate
  names rewicov::site_covariates() produces);
- core.us_state, us_county, ecoregion_l3 and bcr from files that
  ``ckan rewi-warehouse load-boundaries`` has already downloaded and
  verified (sha256) into the boundaries directory. Nothing is downloaded
  here: a migration must not depend on the network. With no cached files the
  tables stay empty until ``load-boundaries`` runs.

Revision ID: wh0002_reference_data
Revises: wh0001_initial
Create Date: 2026-10-15

"""
import csv
import logging
import os

import sqlalchemy as sa
from alembic import context, op

from ckanext.rewi_schemas.warehouse import boundaries
from ckanext.rewi_schemas.warehouse.migrate import DATA_DIR

revision = 'wh0002_reference_data'
down_revision = 'wh0001_initial'
branch_labels = None
depends_on = None

log = logging.getLogger('alembic.runtime.migration')

DEFINITIONS = os.path.join(DATA_DIR, 'predictor_definitions.csv')


def _definitions():
    with open(DEFINITIONS, encoding='utf-8-sig', newline='') as fh:
        for row in csv.DictReader(fh):
            variable = (row.get('Variable') or '').strip()
            if variable:
                yield {
                    'variable': variable,
                    'unit': (row.get('Unit') or '').strip() or None,
                    'details': (row.get('Details') or '').strip() or None,
                    'source': (row.get('Source') or '').strip() or None,
                    'online_link': (row.get('Online link') or '').strip()
                    or None,
                }


def _boundaries_dir():
    attributes = context.config.attributes
    return (attributes.get('rewi_boundaries_path')
            or os.environ.get('REWI_WH_BOUNDARIES_PATH') or '')


def upgrade():
    bind = op.get_bind()
    statement = sa.text(
        'INSERT INTO covariates.definition '
        '(variable, unit, details, source, online_link) '
        'VALUES (:variable, :unit, :details, :source, :online_link) '
        'ON CONFLICT (variable) DO UPDATE SET unit = EXCLUDED.unit, '
        'details = EXCLUDED.details, source = EXCLUDED.source, '
        'online_link = EXCLUDED.online_link')
    for row in _definitions():
        bind.execute(statement, row)
    directory = _boundaries_dir()
    loaded = boundaries.load_cached(bind, directory) if directory else {}
    if loaded:
        log.info('Loaded cached boundaries: %s', loaded)
    else:
        log.info('No cached boundary files; run `ckan rewi-warehouse '
                 'load-boundaries`')


def downgrade():
    bind = op.get_bind()
    for table in ('core.bcr', 'core.ecoregion_l3', 'core.us_county',
                  'core.us_state', 'covariates.definition'):
        bind.execute(sa.text('DELETE FROM {}'.format(table)))
