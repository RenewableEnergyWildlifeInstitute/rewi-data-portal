# encoding: utf-8
"""What the portal publishes as DCAT (``dcat_us_3 rewi_dcat``).

Needs the CKAN test stack (``make test``): records are created through the
real actions and read back through package_show, the catalog endpoint and
the dataset endpoints.
"""
import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, SKOS

from .conftest import BASE_URI, ckan_markers

pytestmark = ckan_markers()

DCT = 'http://purl.org/dc/terms/'
DCAT = 'http://www.w3.org/ns/dcat#'
ACCESS = 'http://publications.europa.eu/resource/authority/access-right/'
CAMTRAP = ('https://raw.githubusercontent.com/tdwg/camtrap-dp/1.0.2/'
           'camtrap-dp-profile.json')


def U(iri):
    return URIRef(iri)


def dataset_ref(pkg):
    return U('{}/dataset/{}'.format(BASE_URI, pkg['id']))


def show(pkg_id):
    from ckan.tests import helpers
    return helpers.call_action('package_show', id=pkg_id)


def link_resource(pkg):
    from ckan.tests import helpers
    helpers.call_action('resource_create', package_id=pkg['id'],
                        url='https://files.example.org/report.pdf',
                        name='Report', format='PDF')
    return show(pkg['id'])


def objects(graph, subject, predicate):
    return set(graph.objects(subject, U(predicate)))


class TestTiers:
    def test_public(self, make_dataset, serialize):
        pkg = link_resource(make_dataset(rewi_package_type='unvalidated',
                                         tier='public'))
        graph, _ = serialize(pkg)
        ref = dataset_ref(pkg)
        assert objects(graph, ref, DCT + 'accessRights') == {
            U(ACCESS + 'PUBLIC')}
        (dist,) = objects(graph, ref, DCAT + 'distribution')
        # Public files stay downloadable (login still required, R2).
        assert objects(graph, dist, DCAT + 'accessURL')

    def test_meta_only_has_no_download_url(self, make_dataset, serialize):
        pkg = link_resource(make_dataset(rewi_package_type='unvalidated',
                                         tier='meta_only'))
        graph, text = serialize(pkg)
        ref = dataset_ref(pkg)
        assert objects(graph, ref, DCT + 'accessRights') == {
            U(ACCESS + 'RESTRICTED')}
        assert not list(graph.triples((None, U(DCAT + 'downloadURL'), None)))
        (dist,) = objects(graph, ref, DCAT + 'distribution')
        assert objects(graph, dist, DCAT + 'accessURL') == {
            U('{}/dataset/{}/request-access'.format(BASE_URI, pkg['id']))}
        assert 'files.example.org' not in text

    def test_embargoed_public_has_no_download_url_until_the_date(
            self, make_dataset, serialize):
        """architecture.md 6.7, E15: under embargo a Public dataset's
        distributions point at the request page; once the date has come
        they are Public again."""
        import datetime
        from ckan.tests import helpers
        from ckanext.rewi_schemas.access import embargo
        later = (embargo.today_utc() + datetime.timedelta(days=30))
        pkg = link_resource(make_dataset(
            rewi_package_type='unvalidated', tier='public',
            rewi_embargo_until=later.isoformat(),
            rewi_embargo_reason='Paper under review'))
        graph, text = serialize(pkg)
        ref = dataset_ref(pkg)
        assert objects(graph, ref, DCT + 'accessRights') == {
            U(ACCESS + 'PUBLIC')}
        assert not list(graph.triples((None, U(DCAT + 'downloadURL'), None)))
        (dist,) = objects(graph, ref, DCAT + 'distribution')
        assert objects(graph, dist, DCAT + 'accessURL') == {
            U('{}/dataset/{}/request-access'.format(BASE_URI, pkg['id']))}
        assert 'files.example.org' not in text

        helpers.call_action('package_patch', id=pkg['id'],
                            rewi_embargo_until=embargo.today_utc().isoformat())
        graph, text = serialize(show(pkg['id']))
        assert 'request-access' not in text

    def test_private_dataset_is_dropped_by_the_profile(self, make_dataset,
                                                       serialize):
        pkg = link_resource(make_dataset(rewi_package_type='unvalidated',
                                         tier='private'))
        graph, text = serialize(pkg)
        assert not list(graph.triples((dataset_ref(pkg), None, None)))
        assert pkg['title'] not in text
        assert 'files.example.org' not in text

    def test_private_dataset_never_in_catalog(self, app, make_dataset,
                                              sysadmin):
        from ckan.tests import factories
        public = make_dataset(rewi_package_type='unvalidated', tier='public')
        meta = make_dataset(rewi_package_type='unvalidated', tier='meta_only')
        private = make_dataset(rewi_package_type='unvalidated',
                               tier='private', title='Secret owl nests')
        token = factories.APIToken(user=sysadmin['name'])['token']
        for headers in ({}, {'Authorization': token}):
            resp = app.get('/catalog.ttl', headers=headers)
            assert resp.status_code == 200
            graph = Graph().parse(data=resp.body, format='turtle')
            datasets = set(graph.subjects(RDF.type, U(DCAT + 'Dataset')))
            assert dataset_ref(public) in datasets
            assert dataset_ref(meta) in datasets
            assert dataset_ref(private) not in datasets
            assert 'Secret owl nests' not in resp.body

    def test_private_dataset_endpoint_refused(self, app, make_dataset,
                                              sysadmin):
        from ckan.tests import factories
        private = make_dataset(rewi_package_type='unvalidated',
                               tier='private')
        token = factories.APIToken(user=sysadmin['name'])['token']
        for headers in ({}, {'Authorization': token}):
            resp = app.get('/dataset/{}.ttl'.format(private['id']),
                           headers=headers)
            assert resp.status_code in (403, 404)
            assert private['title'] not in resp.body

    def test_public_dataset_endpoints(self, app, make_dataset):
        pkg = make_dataset(rewi_package_type='unvalidated', tier='public')
        resp = app.get('/dataset/{}.ttl'.format(pkg['id']))
        assert resp.status_code == 200
        graph = Graph().parse(data=resp.body, format='turtle')
        assert (dataset_ref(pkg), RDF.type, U(DCAT + 'Dataset')) in graph
        resp = app.get('/dataset/{}.jsonld'.format(pkg['id']))
        assert resp.status_code == 200
        assert pkg['title'] in resp.body


class TestCrosswalkRows:
    def test_camtrap_conforms_to_tdwg_profile(self, make_dataset, serialize):
        pkg = make_dataset()
        graph, _ = serialize(show(pkg['id']))
        assert U(CAMTRAP) in objects(graph, dataset_ref(pkg),
                                     DCT + 'conformsTo')
        assert (U(CAMTRAP), RDF.type, U(DCT + 'Standard')) in graph

    def test_unvalidated_conforms_to_nothing(self, make_dataset, serialize):
        pkg = make_dataset(rewi_package_type='unvalidated')
        graph, _ = serialize(show(pkg['id']))
        assert not objects(graph, dataset_ref(pkg), DCT + 'conformsTo')

    def test_type_without_conforms_to_points_at_type_page(
            self, make_dataset, serialize, monkeypatch):
        from ckanext.rewi_schemas import registry
        monkeypatch.setattr(registry.get_type('rewi_operations_v1'),
                            'conforms_to', None)
        pkg = make_dataset(rewi_package_type='rewi_operations_v1')
        graph, _ = serialize(show(pkg['id']))
        assert objects(graph, dataset_ref(pkg), DCT + 'conformsTo') == {
            U(BASE_URI + '/package-types/rewi_operations_v1')}

    def test_is_part_of_project(self, make_dataset, make_project, serialize):
        project = make_project()
        pkg = make_dataset(research_project=project['id'])
        graph, _ = serialize(show(pkg['id']))
        assert objects(graph, dataset_ref(pkg), DCT + 'isPartOf') == {
            U('{}/project/{}'.format(BASE_URI, project['name']))}

    def test_private_project_is_not_named(self, make_dataset, make_project,
                                          serialize):
        project = make_project(private=True, rewi_access_tier='private')
        pkg = make_dataset(research_project=project['id'])
        graph, text = serialize(show(pkg['id']))
        assert not objects(graph, dataset_ref(pkg), DCT + 'isPartOf')
        assert project['name'] not in text

    def test_project_uri_is_its_page(self, make_project, serialize):
        project = make_project()
        graph, _ = serialize(show(project['id']))
        ref = U('{}/project/{}'.format(BASE_URI, project['name']))
        assert (ref, RDF.type, U(DCAT + 'Dataset')) in graph

    def test_paper(self, make_dataset, make_paper, serialize):
        cited = make_dataset()
        hidden = make_dataset(tier='private')
        paper = make_paper(related_datasets=[cited['id'], hidden['id']],
                           doi='10.1002/JWMG.22001')
        paper_ref = U('{}/paper/{}'.format(BASE_URI, paper['name']))

        graph, text = serialize(show(paper['id']))
        assert (paper_ref, RDF.type,
                U('http://schema.org/ScholarlyArticle')) in graph
        assert objects(graph, paper_ref, DCT + 'references') == {
            dataset_ref(cited)}
        assert (dataset_ref(cited), U(DCT + 'isReferencedBy'),
                paper_ref) in graph
        assert hidden['id'] not in text
        doi = U('https://doi.org/10.1002/jwmg.22001')
        assert doi in objects(graph, paper_ref,
                              'http://www.w3.org/ns/adms#identifier')
        assert (doi, SKOS.notation, Literal('10.1002/jwmg.22001')) in graph

        # The dataset side: each paper citing it.
        graph, _ = serialize(show(cited['id']))
        assert objects(graph, dataset_ref(cited),
                       DCT + 'isReferencedBy') == {paper_ref}

    def test_taxa_states_and_status(self, make_dataset, serialize):
        pkg = make_dataset(rewi_taxa=['Odocoileus virginianus'],
                           rewi_states=['TX', 'OK'])
        graph, _ = serialize(show(pkg['id']))
        ref = dataset_ref(pkg)
        assert Literal('Odocoileus virginianus') in objects(
            graph, ref, DCAT + 'keyword')
        taxa = [n for n in objects(graph, ref, DCT + 'subject')
                if (n, RDF.type, U('http://rs.tdwg.org/dwc/terms/Taxon'))
                in graph]
        assert len(taxa) == 1
        notations = {str(o) for n in objects(graph, ref, DCT + 'spatial')
                     for o in graph.objects(n, SKOS.notation)}
        assert notations == {'TX', 'OK'}
        (annotation,) = objects(graph, ref,
                                'http://www.w3.org/ns/dqv#hasQualityAnnotation')
        (body,) = graph.objects(annotation,
                                U('http://www.w3.org/ns/oa#hasBody'))
        assert (body, RDF.value, Literal('pending')) in graph

    @pytest.mark.parametrize('license_id', ['cc-by-sa'])
    def test_licence_on_dataset_and_distributions(self, make_dataset,
                                                  serialize, license_id):
        # PUBLIC data are CC BY-SA 4.0 (client decision 2026-12-11).
        pkg = link_resource(make_dataset(rewi_package_type='unvalidated',
                                         license_id=license_id))
        assert pkg['license_id'] == license_id
        graph, _ = serialize(pkg)
        ref = dataset_ref(pkg)
        # The register's URL: creativecommons.org with
        # ckan/config/licenses.json, opendefinition.org with CKAN's default.
        assert pkg['license_url']
        licence = U(pkg['license_url'])
        assert objects(graph, ref, DCT + 'license') == {licence}
        (dist,) = objects(graph, ref, DCAT + 'distribution')
        assert objects(graph, dist, DCT + 'license') == {licence}


@pytest.mark.usefixtures('with_request_context')
def test_structured_data_uses_schemaorg(app, make_dataset):
    """The dataset page embeds schema.org JSON-LD (structured_data plugin
    with ckanext.dcat.structured_data.profiles = schemaorg)."""
    pytest.importorskip('ckanext.dcat.helpers')
    from ckanext.dcat.helpers import structured_data
    pkg = make_dataset(rewi_package_type='unvalidated')
    data = structured_data(show(pkg['id']), profiles=['schemaorg'])
    assert 'schema.org' in data and pkg['title'] in data
