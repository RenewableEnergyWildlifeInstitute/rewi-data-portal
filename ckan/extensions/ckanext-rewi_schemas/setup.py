from setuptools import setup, find_packages

version = '0.1.0'

setup(
    name='ckanext-rewi_schemas',
    version=version,
    description="Metadata schemas for the REWI Research Database",
    long_description="""
    ckanext-scheming dataset schemas for the REWI Research Database CKAN
    instance, plus a small plugin that lets resources pick an approved
    Frictionless Table Schema from a dropdown instead of uploading their own.
    """,
    classifiers=[],
    keywords='ckan scheming rewi',
    author='REWI',
    author_email='awilk@rewi.org',
    url='https://github.com/rewi/ckanext-rewi_schemas',
    license='AGPL',
    packages=find_packages(exclude=['tests']),
    namespace_packages=['ckanext'],
    include_package_data=True,
    package_data={
        'ckanext.rewi_schemas': ['schemas/*.json', 'validation_templates/*.json'],
    },
    zip_safe=False,
    install_requires=[],
    entry_points="""
    [ckan.plugins]
    rewi_schemas=ckanext.rewi_schemas.plugin:RewiSchemasPlugin
    """,
)
