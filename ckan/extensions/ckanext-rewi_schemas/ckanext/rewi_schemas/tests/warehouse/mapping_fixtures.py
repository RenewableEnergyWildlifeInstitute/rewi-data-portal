# encoding: utf-8
"""Mappings that misbehave, for the failure-path tests."""
from ckanext.rewi_schemas.warehouse.mappings import camtrap_dp

SLICE_TABLES = camtrap_dp.SLICE_TABLES


def failing_load(conn, staging, ctx):
    """Inserts the full slice, then fails: the transaction must roll back
    both the inserts and the delete of the previous slice."""
    camtrap_dp.load(conn, staging, ctx)
    raise RuntimeError('mapping exploded after inserting')
