# encoding: utf-8
"""Insights: marts, public statistics, the coverage map, the logged-in
dashboards with 5/3 suppression and the organization dashboard
(rewi_insights plugin; R15, R23, R24, R25; architecture.md 10.1-10.3).

Modules, from the database outwards:

- ``marts/*.sql`` + ``marts``: the ``mart.*`` materialized views and
  SECURITY DEFINER functions, templated with the 5/3 thresholds and applied
  idempotently outside alembic (``ckan rewi-insights refresh-marts
  --recreate``); CKAN-free, so they are testable against PostGIS alone;
- ``config``: the ``rewi.insights.*`` settings;
- ``jobs``: ``refresh_marts()``, the debounced job component warehouse
  enqueues after every load;
- ``queries``: reads of the marts as ``wh_mart``;
- ``cache``: the Redis cache in front of every action (600 s);
- ``geo``: the bundled Census 1:20m states and GeoJSON building;
- ``dashboard``: the organization dashboard (R23) and its CSV export;
- ``actions``, ``auth``, ``helpers``, ``views``, ``cli``, ``plugin``: the
  CKAN side.
"""
