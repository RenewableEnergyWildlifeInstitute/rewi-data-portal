# encoding: utf-8
# Vendored verbatim from https://github.com/RenewableEnergyWildlifeInstitute/ckanext-rewi_schemas
# standards/scripts/checks.py at commit 42319f63c419e2c5a53f73efdda99a0dc0b41d8c. Do not edit: change it in the
# standards repository and re-run ckan/tools/vendor_rewi_standards.py.
# Everything below this header is byte-identical to the vendored file.
"""REWI frictionless checks for what frictionless 5.18 does not enforce.

- ``unique_keys``: Table Schema ``uniqueKeys`` (Data Package v2). frictionless
  5.18 keeps the property but never checks it (rule D02).
- ``exclusive_minimum``: the field property ``"rewi:exclusiveMinimum": m``.
  Fields carry ``constraints.minimum: m`` as well, so a value below m already
  fails natively; this check rejects a value equal to m (rule R14).

This file is portal-neutral and has no imports beyond frictionless and attrs,
so a portal can vendor it verbatim. MIT licence (LICENSE-CODE).
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import attrs
from frictionless import Check, errors

EXCLUSIVE_MINIMUM = 'rewi:exclusiveMinimum'


@attrs.define(kw_only=True, repr=False)
class unique_keys(Check):
    """Each ``uniqueKeys`` combination appears at most once. A combination
    with an empty cell is skipped, as SQL UNIQUE does."""

    type = 'rewi-unique-keys'
    Errors = [errors.UniqueError]

    def connect(self, resource):
        super().connect(resource)
        schema = resource.schema
        keys = (schema.custom or {}).get('uniqueKeys') or [] if schema else []
        names = set(schema.field_names) if schema else set()
        self.__keys: List[Tuple[str, ...]] = [
            tuple(key) for key in keys
            if isinstance(key, list) and key and set(key) <= names]
        self.__seen: Dict[Tuple[str, ...], Dict[tuple, int]] = {
            key: {} for key in self.__keys}

    def validate_row(self, row):
        for key in self.__keys:
            values = tuple(row[name] for name in key)
            if any(value is None for value in values):
                continue
            seen = self.__seen[key]
            first = seen.get(values)
            if first is not None:
                yield errors.UniqueError.from_row(
                    row,
                    note='uniqueKeys [{}] duplicates row {}'.format(
                        ', '.join(key), first),
                    field_name=key[0])
            else:
                seen[values] = row.row_number


@attrs.define(kw_only=True, repr=False)
class exclusive_minimum(Check):
    """A field with ``"rewi:exclusiveMinimum": m`` must be greater than m."""

    type = 'rewi-exclusive-minimum'
    Errors = [errors.ConstraintError]

    def connect(self, resource):
        super().connect(resource)
        self.__bounds: List[Tuple[str, float]] = []
        for field in (resource.schema.fields if resource.schema else []):
            bound = (field.custom or {}).get(EXCLUSIVE_MINIMUM)
            if isinstance(bound, (int, float)) and not isinstance(bound, bool):
                self.__bounds.append((field.name, bound))

    def validate_row(self, row):
        for name, bound in self.__bounds:
            value = row[name]
            # Below the bound is caught by constraints.minimum; equal is ours.
            if value is not None and not isinstance(value, bool) \
                    and value == bound:
                yield errors.ConstraintError.from_row(
                    row,
                    note='constraint "exclusiveMinimum" is "{}"'.format(bound),
                    field_name=name)


def rewi_checks():
    """Both checks, for ``Checklist(checks=rewi_checks())``."""
    return [unique_keys(), exclusive_minimum()]
