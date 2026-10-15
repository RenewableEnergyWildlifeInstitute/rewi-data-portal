from setuptools import setup, find_packages

version = '0.2.0'

setup(
    name='ckanext-rewi_schemas',
    version=version,
    description="CKAN plugins for the REWI unified wildlife data portal",
    long_description="""
    The CKAN side of the REWI unified wildlife data portal: ckanext-scheming
    schemas, a registry of Frictionless data-package types with resource- and
    package-level validation, access tiers, research projects and papers,
    the Wildlife Evidence Warehouse loader, DCAT publishing, the rewi.org
    theme, insight dashboards and the app gallery. Each concern is a separate
    plugin in this one distribution.
    """,
    classifiers=[],
    keywords='ckan scheming frictionless rewi wildlife',
    author='REWI',
    author_email='awilk@rewi.org',
    url='https://github.com/rewi/rewi-data-portal',
    license='AGPL',
    packages=find_packages(exclude=['tests']),
    namespace_packages=['ckanext'],
    include_package_data=True,
    package_data={
        'ckanext.rewi_schemas': [
            'schemas/*.json',
            'validation_templates/*.json',
            'package_types/**/*',
            'templates/**/*',
            'migration/**/*',
            'packages/assets/**/*',
            'access/**/*',
            'research/**/*',
            'theme/**/*',
            'insights/**/*',
            'apps/**/*',
            'dcat/**/*',
            'warehouse/**/*',
            'seed/**/*',
        ],
    },
    zip_safe=False,
    install_requires=[
        # Pinned for the image in ckan/requirements-ext.txt; frictionless
        # comes from the ckanext-validation fork (5.18.0).
        'PyYAML',
        'jsonschema',
    ],
    entry_points="""
    [ckan.plugins]
    rewi_schemas=ckanext.rewi_schemas.plugin:RewiSchemasPlugin
    rewi_access=ckanext.rewi_schemas.access.plugin:RewiAccessPlugin
    rewi_research=ckanext.rewi_schemas.research.plugin:RewiResearchPlugin
    rewi_warehouse=ckanext.rewi_schemas.warehouse.plugin:RewiWarehousePlugin
    rewi_dcat=ckanext.rewi_schemas.dcat.plugin:RewiDcatPlugin
    rewi_theme=ckanext.rewi_schemas.theme.plugin:RewiThemePlugin
    rewi_insights=ckanext.rewi_schemas.insights.plugin:RewiInsightsPlugin
    rewi_apps=ckanext.rewi_schemas.apps.plugin:RewiAppsPlugin
    rewi_seed=ckanext.rewi_schemas.seed.plugin:RewiSeedPlugin

    [ckan.rdf.profiles]
    rewi_dcat=ckanext.rewi_schemas.dcat.profiles:RewiDCATProfile
    """,
)
