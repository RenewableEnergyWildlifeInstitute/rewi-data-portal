# encoding: utf-8
"""Plugin interfaces for extending the package-type system (R8, R13).

Most new types need no code at all: drop a directory with
``package_type.yaml`` into ``rewi.package_types.extra_paths``. These
interfaces exist for the two things a directory cannot do:

- ship types inside a pip-installable ``ckanext-rewi_pt_<x>`` distribution,
  and register custom frictionless checks (IRewiPackageType);
- react when a package has been validated, which is how the Warehouse
  promotion job is triggered (IRewiPackageValidation).
"""
from typing import Callable, Dict, List

from ckan.plugins.interfaces import Interface


class IRewiPackageType(Interface):
    """Contribute package types and package-level checks."""

    def rewi_package_type_paths(self) -> List[str]:
        """Return directories that hold ``package_type.yaml`` (or whose
        immediate children do). Loaded after the built-in types and
        ``rewi.package_types.extra_paths``; a duplicate key is skipped."""
        return []

    def rewi_package_checks(self) -> Dict[str, Callable]:
        """Return ``{name: factory}``. A manifest that lists ``name`` in
        ``package_checks`` gets ``factory(package_type)`` added to the
        frictionless checklist; the factory must return a
        ``frictionless.Check`` instance (or a list of them)."""
        return {}


class IRewiPackageValidation(Interface):
    """Notified after every package-level validation that reaches a
    verdict (architecture.md section 5.2, step 3)."""

    def after_package_validation(self, package_id: str, status: str,
                                 fingerprint: str, report: dict) -> None:
        """Called from the ``evidence`` worker once the
        ``rewi_package_validation`` row is written and the dataset is
        patched. ``status`` is ``'success'`` or ``'failure'``. Exceptions are
        logged and do not stop other implementers."""
