# encoding: utf-8
"""``rewi_research``: research projects, papers and unified search (R5, R16).

Implements architecture.md sections 7 and 8. Projects and papers are
ckanext-scheming dataset types (``project`` and ``paper``), so they get Solr
ranking, facets, DCAT, the activity trail, an owner organization and a tier
for free. Links live on the child: a dataset names its ``research_project``,
a paper its ``research_projects`` and ``related_datasets``.

The modules ``config``, ``doi``, ``citation``, ``crossref``, ``indexing``,
``search_params`` and ``papers_csv`` are plain Python (no CKAN imports) so
they can be unit-tested anywhere; the CKAN-facing code lives in
``validators``, ``links``, ``actions``, ``helpers``, ``views``, ``cli`` and
``plugin``.
"""
