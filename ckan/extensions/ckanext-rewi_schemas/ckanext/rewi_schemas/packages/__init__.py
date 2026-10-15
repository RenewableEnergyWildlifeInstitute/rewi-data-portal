# encoding: utf-8
"""Package-level validation (architecture.md section 5.2).

- ``fingerprint``: what counts as "the data changed";
- ``validation``: building a Data Package descriptor and validating it
  with frictionless, independent of CKAN so it can be tested in isolation;
- ``jobs``: the ``evidence`` queue job that ties the two to CKAN;
- ``model``: the ``rewi_package_validation`` history table;
- ``actions``, ``importer``, ``views``, ``cli``: the API, the
  datapackage/zip import, the /package-types pages and ``ckan rewi-types``.
"""
