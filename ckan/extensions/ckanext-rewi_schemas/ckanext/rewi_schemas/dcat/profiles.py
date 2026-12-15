# encoding: utf-8
"""``rewi_dcat``: the REWI layer on top of ckanext-dcat's ``dcat_us_3``.

Configured as ``ckanext.dcat.rdf.profiles = dcat_us_3 rewi_dcat``, so this
profile always runs **after** dcat_us_3 on the same graph (export) and the
same dataset dict (parse). dcat_us_3 handles the generic fields (title,
description, keywords, contact, publisher, temporal, spatial geometry);
this profile adds what only REWI knows: the access tier, the package type's
standard, project and paper links, DOIs, states, taxa and the validation
verdict, and it strips download links from restricted data.

What is emitted for each field is not written here: every handler reads
its predicate (and value tables, URI templates) from ``crosswalk.yaml``,
which is also rendered into docs/developer/dcat-crosswalk.md and drives the
round-trip tests. Handler ``<name>`` is the method pair ``_export_<name>``
and ``_parse_<name>``.

Private datasets never reach this profile through the catalog
(``package_search`` excludes them) or ``/dataset/<id>.<fmt>`` (the chained
``dcat_dataset_show`` auth refuses them). If one ever does, its triples are
removed from the graph as a last line of defence (architecture.md E15).
"""
import json
import logging
from typing import Iterable, List, Optional

from rdflib import BNode, Literal, URIRef
from rdflib.namespace import Namespace, RDF, RDFS, SKOS, XSD

from ckanext.dcat.profiles import RDFProfile
from ckanext.dcat.utils import catalog_uri

from ckanext.rewi_schemas.access import embargo
from ckanext.rewi_schemas.dcat import crosswalk, derive, lookups

log = logging.getLogger(__name__)

TIER_PUBLIC = 'public'
TIER_META_ONLY = 'meta_only'
TIER_PRIVATE = 'private'
VALIDATION_STATUSES = ('pending', 'success', 'failure', 'unvalidated')


def _ns(cw, prefix):
    return Namespace(cw.prefixes[prefix])


def as_list(value) -> List[str]:
    """A CKAN multi-value (list, JSON list string or comma string) as a list.

    package_show returns scheming ``multiple_text`` fields as lists, but
    extras, harvested dicts and older records hold JSON or comma strings.
    """
    return lookups._as_list(value)


def is_private(dataset_dict) -> bool:
    """True for datasets that must never appear in RDF."""
    private = dataset_dict.get('private')
    if isinstance(private, str):
        private = private.strip().lower() in ('true', '1', 'yes')
    return bool(private) or get_value(
        dataset_dict, 'rewi_access_tier') == TIER_PRIVATE


def get_value(dataset_dict, key, default=None):
    """A field from the root of a dataset dict or, failing that, its extras."""
    value = dataset_dict.get(key)
    if value not in (None, ''):
        return value
    for extra in dataset_dict.get('extras') or []:
        if extra.get('key') == key and extra.get('value') not in (None, ''):
            return extra['value']
    return default


def pop_value(dataset_dict, key):
    """Remove ``key`` from the root and the extras; return the last value."""
    value = dataset_dict.pop(key, None)
    kept = []
    for extra in dataset_dict.get('extras') or []:
        if extra.get('key') == key:
            value = extra.get('value')
        else:
            kept.append(extra)
    if 'extras' in dataset_dict:
        dataset_dict['extras'] = kept
    return value


class RewiDCATProfile(RDFProfile):
    """REWI fields <-> DCAT, as listed in crosswalk.yaml."""

    def __init__(self, graph, *args, **kwargs):
        super().__init__(graph, *args, **kwargs)
        self.cw = crosswalk.get()
        for prefix, iri in self.cw.prefixes.items():
            self.g.bind(prefix, Namespace(iri))
        self.DCT = _ns(self.cw, 'dct')
        self.DCAT = _ns(self.cw, 'dcat')
        self.ADMS = _ns(self.cw, 'adms')
        self.DQV = _ns(self.cw, 'dqv')
        self.OA = _ns(self.cw, 'oa')
        self.DWC = _ns(self.cw, 'dwc')
        self.LOCN = _ns(self.cw, 'locn')
        self.SCHEMA = _ns(self.cw, 'schema')

    # -- helpers --------------------------------------------------------------

    @property
    def base(self) -> str:
        return catalog_uri().rstrip('/')

    def _p(self, row, key='predicate') -> URIRef:
        """The full IRI of a row's ``predicate`` (or another CURIE key)."""
        curie = row.predicate if key == 'predicate' else row.get(key)
        return URIRef(self.cw.expand(curie))

    def _uri(self, kind, **values) -> URIRef:
        return URIRef(self.cw.uri(kind, self.base, **values))

    def _match(self, node):
        if not isinstance(node, URIRef):
            return None
        return self.cw.match_uri(str(node), self.base)

    def _distributions_of(self, dataset_ref) -> List:
        return list(self.g.objects(dataset_ref, self.DCAT.distribution))

    def _dataset_type(self, dataset_dict, dataset_ref=None) -> str:
        if dataset_ref is not None and (
                dataset_ref, RDF.type, self.SCHEMA.ScholarlyArticle) in self.g:
            return lookups.PAPER_TYPE
        return dataset_dict.get('type') or 'dataset'

    def _set(self, dataset_dict, key, value):
        """Store a parsed value where the scheming schema expects it (root
        for schema fields, an extra otherwise), replacing earlier values."""
        pop_value(dataset_dict, key)
        self._set_dataset_value(dataset_dict, key, value)

    def _set_list(self, dataset_dict, key, values):
        pop_value(dataset_dict, key)
        self._set_list_dataset_value(dataset_dict, key, list(values))

    def _drop_extra_values(self, dataset_dict, key, values: Iterable[str]):
        """Remove ``values`` from the JSON-list field ``key`` that dcat_us_3
        filled (e.g. ``conforms_to``) once this profile has mapped them to a
        REWI field; drop the field when nothing is left."""
        values = {str(v) for v in values}
        current = get_value(dataset_dict, key)
        if current is None:
            return
        remaining = [v for v in as_list(current) if v not in values]
        in_root = key in dataset_dict
        pop_value(dataset_dict, key)
        if not remaining:
            return
        if in_root:
            dataset_dict[key] = remaining
        else:
            dataset_dict.setdefault('extras', []).append(
                {'key': key, 'value': json.dumps(remaining)})

    def _purge(self, dataset_ref):
        """Remove a dataset and everything only it points at."""
        seen = set()
        stack = [dataset_ref]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            for predicate, obj in list(self.g.predicate_objects(node)):
                if isinstance(obj, BNode) or predicate == self.DCAT.distribution:
                    stack.append(obj)
            self.g.remove((node, None, None))
        self.g.remove((None, None, dataset_ref))

    # -- RDFProfile entry points ----------------------------------------------

    def graph_from_dataset(self, dataset_dict, dataset_ref):
        if is_private(dataset_dict):
            log.warning('Refusing to serialise private dataset %s',
                        dataset_dict.get('id'))
            self._purge(dataset_ref)
            return
        dataset_type = self._dataset_type(dataset_dict)
        for row in self.cw.handled_rows():
            if row.applies(dataset_type):
                getattr(self, '_export_' + row.handler)(
                    row, dataset_dict, dataset_ref)

    def parse_dataset(self, dataset_dict, dataset_ref):
        dataset_type = self._dataset_type(dataset_dict, dataset_ref)
        for row in self.cw.handled_rows():
            if row.applies(dataset_type):
                getattr(self, '_parse_' + row.handler)(
                    row, dataset_dict, dataset_ref)
        return dataset_dict

    def graph_from_catalog(self, catalog_dict, catalog_ref):
        for prefix, iri in self.cw.prefixes.items():
            self.g.bind(prefix, Namespace(iri))

    # -- access tier ----------------------------------------------------------

    def _export_access_tier(self, row, dataset_dict, dataset_ref):
        tier = get_value(dataset_dict, 'rewi_access_tier')
        uri = (row.get('values') or {}).get(tier)
        if not uri:
            return
        predicate = self._p(row)
        self.g.remove((dataset_ref, predicate, None))
        self.g.add((dataset_ref, predicate, URIRef(uri)))
        self.g.add((URIRef(uri), RDF.type, self.DCT.RightsStatement))

    def _tier_for(self, row, node) -> Optional[str]:
        values = row.get('values') or {}
        aliases = row.get('aliases') or {}
        texts = []
        if isinstance(node, BNode):
            texts = [str(o) for o in self.g.objects(node, RDFS.label)]
        else:
            texts = [str(node)]
        for text in texts:
            for tier, uri in values.items():
                if text.rstrip('/') == uri:
                    return tier
            code = text.rstrip('/').rsplit('/', 1)[-1].strip()
            for tier, names in aliases.items():
                if code in names or code.lower() in [n.lower() for n in names]:
                    return tier
        return None

    def _parse_access_tier(self, row, dataset_dict, dataset_ref):
        for node in self.g.objects(dataset_ref, self._p(row)):
            tier = self._tier_for(row, node)
            if tier:
                self._set(dataset_dict, 'rewi_access_tier', tier)
                pop_value(dataset_dict, 'access_rights')
                return

    # -- package type -> dct:conformsTo ---------------------------------------

    def _standard_uri(self, type_key) -> Optional[str]:
        from ckanext.rewi_schemas import registry
        if not type_key or type_key == registry.UNVALIDATED:
            return None
        ptype = registry.get_type(type_key)
        if ptype is None:
            return None
        if ptype.conforms_to:
            return ptype.conforms_to
        return self.cw.uri('package_type', self.base, key=ptype.key)

    def _export_package_type(self, row, dataset_dict, dataset_ref):
        uri = self._standard_uri(get_value(dataset_dict, 'rewi_package_type'))
        if not uri:
            return
        self.g.add((dataset_ref, self._p(row), URIRef(uri)))
        self.g.add((URIRef(uri), RDF.type, self.DCT.Standard))

    def _type_for_standard(self, uri: str) -> Optional[str]:
        from ckanext.rewi_schemas import registry
        match = self.cw.match_uri(uri, self.base)
        if match and match[0] == 'package_type' and registry.get_type(match[1]):
            return match[1]
        for key in registry.type_keys():
            ptype = registry.get_type(key)
            if ptype and ptype.conforms_to and (
                    ptype.conforms_to.rstrip('/') == uri.rstrip('/')):
                return key
        return None

    def _parse_package_type(self, row, dataset_dict, dataset_ref):
        for node in self.g.objects(dataset_ref, self._p(row)):
            key = self._type_for_standard(str(node))
            if key:
                self._set(dataset_dict, 'rewi_package_type', key)
                self._drop_extra_values(dataset_dict, 'conforms_to',
                                        [str(node)])
                return

    # -- research project -> dct:isPartOf -------------------------------------

    def _export_research_project(self, row, dataset_dict, dataset_ref):
        name = lookups.project_name(get_value(dataset_dict, 'research_project'))
        if not name:
            return
        self.g.add((dataset_ref, self._p(row),
                    URIRef(self._project_uri(row, name))))

    def _project_uri(self, row, name) -> str:
        template = (row.get('templates') or {}).get('project')
        if template:
            return template.format(base=self.base, name=name)
        return self.cw.uri('project', self.base, name=name)

    def _parse_research_project(self, row, dataset_dict, dataset_ref):
        for node in self.g.objects(dataset_ref, self._p(row)):
            match = self._match(node)
            if not match or match[0] != 'project':
                continue
            project_id = lookups.project_id(match[1])
            if project_id:
                self._set(dataset_dict, 'research_project', project_id)
                return

    # -- papers ---------------------------------------------------------------

    def _export_paper_type(self, row, dataset_dict, dataset_ref):
        self.g.add((dataset_ref, RDF.type, self._p(row)))

    def _parse_paper_type(self, row, dataset_dict, dataset_ref):
        """Nothing to store: harvested records are always created as
        ``dataset`` (papers are curated locally, with a unique DOI). The
        DOI row still records the identifier for the crosswalk."""

    def _paper_ref(self, paper) -> URIRef:
        return self._uri('paper', name=paper['name'])

    def _dataset_ref_for(self, dataset_id) -> Optional[URIRef]:
        from ckanext.dcat.utils import dataset_uri
        public_id = lookups.public_dataset_id(dataset_id)
        if not public_id:
            return None
        return URIRef(dataset_uri({'id': public_id}))

    def _export_related_datasets(self, row, dataset_dict, dataset_ref):
        cited_by = self._p(row)
        cites = self._p(row, 'inverse')
        if self._dataset_type(dataset_dict) == lookups.PAPER_TYPE:
            for dataset_id in as_list(get_value(dataset_dict,
                                                'related_datasets')):
                target = self._dataset_ref_for(dataset_id)
                if target is None:
                    continue  # private or deleted: never named
                self.g.add((dataset_ref, cites, target))
                self.g.add((target, cited_by, dataset_ref))
            return
        if not dataset_dict.get('id'):
            return
        for paper in lookups.papers_citing(dataset_dict['id'],
                                           dataset_dict.get('name')):
            self.g.add((dataset_ref, cited_by, self._paper_ref(paper)))

    def _parse_related_datasets(self, row, dataset_dict, dataset_ref):
        if self._dataset_type(dataset_dict, dataset_ref) != lookups.PAPER_TYPE:
            return
        ids = []
        for node in self.g.objects(dataset_ref, self._p(row, 'inverse')):
            match = self._match(node)
            if not match or match[0] != 'dataset':
                continue
            dataset_id = lookups.public_dataset_id(match[1])
            if dataset_id and dataset_id not in ids:
                ids.append(dataset_id)
        if ids:
            self._set_list(dataset_dict, 'related_datasets', sorted(ids))

    # -- DOI -> adms:identifier -----------------------------------------------

    def _export_doi(self, row, dataset_dict, dataset_ref):
        doi = derive.doi_in(get_value(dataset_dict, 'doi'))
        if not doi:
            return
        node = URIRef('https://doi.org/' + doi)
        self.g.add((dataset_ref, self._p(row), node))
        self.g.add((node, RDF.type, self.ADMS.Identifier))
        self.g.add((node, SKOS.notation, Literal(doi)))
        self.g.add((node, self.ADMS.schemaAgency, Literal('DOI')))

    def _parse_doi(self, row, dataset_dict, dataset_ref):
        found = None
        consumed = []
        for node in self.g.objects(dataset_ref, self._p(row)):
            candidates = [str(node)]
            candidates += [str(n) for n in self.g.objects(node, SKOS.notation)]
            for text in candidates:
                doi = derive.doi_in(text)
                if doi:
                    found = found or doi
                    consumed.append(str(node))
                    break
        if not found:
            for node in self.g.objects(dataset_ref, self.DCT.identifier):
                found = derive.doi_in(str(node))
                if found:
                    break
        if not found:
            return
        self._set(dataset_dict, 'doi', found)
        # dcat_us_3 also listed the identifier nodes (as URIs or blank-node
        # ids) in alternate_identifier; the DOI field now carries them.
        self._drop_extra_values(dataset_dict, 'alternate_identifier', consumed)

    # -- states -> dct:spatial ------------------------------------------------

    def _state_node(self, state) -> BNode:
        node = BNode()
        self.g.add((node, RDF.type, self.DCT.Location))
        self.g.add((node, SKOS.notation, Literal(state.code)))
        self.g.add((node, self.DCT.identifier, Literal(state.fips)))
        self.g.add((node, self.LOCN.geographicName, Literal(state.name)))
        return node

    def existing_state_codes(self, dataset_ref, predicate) -> List[str]:
        codes = []
        for node in self.g.objects(dataset_ref, predicate):
            for notation in self.g.objects(node, SKOS.notation):
                state = derive.state(str(notation))
                if state and state.code not in codes:
                    codes.append(state.code)
        return codes

    def add_states(self, dataset_ref, codes, predicate=None):
        """Attach USPS ``codes`` as REWI-shaped locations (also used by the
        harvester's after_parsing, so derived states parse like ours)."""
        predicate = predicate or self._p(self.cw.row('states'))
        present = self.existing_state_codes(dataset_ref, predicate)
        for code in codes:
            state = derive.state(code)
            if state and state.code not in present:
                self.g.add((dataset_ref, predicate, self._state_node(state)))
                present.append(state.code)

    def _export_states(self, row, dataset_dict, dataset_ref):
        self.add_states(dataset_ref,
                        as_list(get_value(dataset_dict, 'rewi_states')),
                        self._p(row))

    def _parse_states(self, row, dataset_dict, dataset_ref):
        codes = self.existing_state_codes(dataset_ref, self._p(row))
        if codes:
            self._set_list(dataset_dict, 'rewi_states', codes)

    # -- taxa -> dcat:keyword + dct:subject -----------------------------------

    def existing_taxa(self, dataset_ref, subject_predicate) -> List[str]:
        names = []
        for node in self.g.objects(dataset_ref, subject_predicate):
            if (node, RDF.type, self.DWC.Taxon) not in self.g:
                continue
            for name in self.g.objects(node, self.DWC.scientificName):
                if str(name) not in names:
                    names.append(str(name))
        return names

    def add_taxa(self, dataset_ref, names, row=None):
        """Attach scientific ``names`` as keywords plus dwc:Taxon subjects."""
        row = row or self.cw.row('taxa')
        keyword = self._p(row)
        subject = self._p(row, 'subject_predicate')
        present = self.existing_taxa(dataset_ref, subject)
        for name in names:
            name = ' '.join(str(name).split())
            if not name:
                continue
            self.g.add((dataset_ref, keyword, Literal(name)))
            if name in present:
                continue
            node = BNode()
            self.g.add((node, RDF.type, self.DWC.Taxon))
            self.g.add((node, self.DWC.scientificName, Literal(name)))
            self.g.add((dataset_ref, subject, node))
            present.append(name)

    def _export_taxa(self, row, dataset_dict, dataset_ref):
        self.add_taxa(dataset_ref,
                      as_list(get_value(dataset_dict, 'rewi_taxa')), row)

    def _parse_taxa(self, row, dataset_dict, dataset_ref):
        names = self.existing_taxa(dataset_ref,
                                   self._p(row, 'subject_predicate'))
        if not names:
            return
        self._set_list(dataset_dict, 'rewi_taxa', names)
        # The names were also emitted as dcat:keyword, which dcat_us_3 read
        # into tags; they belong to rewi_taxa only.
        if isinstance(dataset_dict.get('tags'), list):
            dataset_dict['tags'] = [
                t for t in dataset_dict['tags']
                if (t.get('name') if isinstance(t, dict) else t) not in names]

    # -- validation status -> dqv:hasQualityAnnotation ------------------------

    def _export_validation_status(self, row, dataset_dict, dataset_ref):
        status = get_value(dataset_dict, 'rewi_package_validation_status')
        if status not in VALIDATION_STATUSES:
            return
        annotation = BNode()
        body = BNode()
        self.g.add((dataset_ref, self._p(row), annotation))
        self.g.add((annotation, RDF.type, self.DQV.QualityAnnotation))
        self.g.add((annotation, self.OA.motivatedBy,
                    self.DQV.qualityAssessment))
        self.g.add((annotation, self.OA.hasTarget, dataset_ref))
        self.g.add((annotation, self.OA.hasBody, body))
        self.g.add((body, RDF.type, self.OA.TextualBody))
        self.g.add((body, RDF.value, Literal(status)))
        validated_at = get_value(dataset_dict, 'rewi_package_validated_at')
        if validated_at:
            self.g.add((annotation, self.DCT.created,
                        Literal(validated_at, datatype=XSD.dateTime)))

    def _parse_validation_status(self, row, dataset_dict, dataset_ref):
        for annotation in self.g.objects(dataset_ref, self._p(row)):
            for body in self.g.objects(annotation, self.OA.hasBody):
                for value in self.g.objects(body, RDF.value):
                    if str(value) in VALIDATION_STATUSES:
                        self._set(dataset_dict,
                                  'rewi_package_validation_status', str(value))
                        return

    # -- restricted distributions ---------------------------------------------

    def _export_restricted_distribution(self, row, dataset_dict, dataset_ref):
        tier = get_value(dataset_dict, 'rewi_access_tier')
        if tier == TIER_PUBLIC:
            # Under embargo, a Public dataset's files are not open to
            # every logged-in user until the date (architecture.md 6.7).
            if not embargo.is_embargoed(
                    get_value(dataset_dict, embargo.UNTIL_FIELD)):
                return
            tier = 'embargoed'
        templates = row.get('templates') or {}
        template = templates.get(tier) or templates['default']
        access_url = URIRef(template.format(
            base=self.base, id=dataset_dict.get('id'),
            name=dataset_dict.get('name')))
        download = self._p(row)
        access = self._p(row, 'access_predicate')
        for distribution in self._distributions_of(dataset_ref):
            for predicate in (download, access):
                for url in list(self.g.objects(distribution, predicate)):
                    self.g.remove((distribution, predicate, url))
                    if not any(self.g.subjects(None, url)):
                        self.g.remove((url, None, None))
            self.g.add((distribution, access, access_url))

    def _parse_restricted_distribution(self, row, dataset_dict, dataset_ref):
        """Nothing to read back: a harvested distribution keeps whichever
        URL dcat_us_3 found (downloadURL, else accessURL)."""

    # -- licence --------------------------------------------------------------

    def _license_node(self, dataset_dict):
        url = (dataset_dict.get('license_url') or '').strip()
        license_id = (dataset_dict.get('license_id') or '').strip()
        if not url and license_id.startswith(('http://', 'https://')):
            url = license_id
        if url:
            return URIRef(url)
        if license_id:
            node = BNode()
            self.g.add((node, self.DCT.identifier, Literal(license_id)))
            return node
        return None

    def _export_license(self, row, dataset_dict, dataset_ref):
        node = self._license_node(dataset_dict)
        if node is None:
            return
        predicate = self._p(row)
        self.g.add((node, RDF.type, self.DCT.LicenseDocument))
        title = dataset_dict.get('license_title')
        if title and title != dataset_dict.get('license_id'):
            self.g.add((node, self.DCT.title, Literal(title)))
        self.g.add((dataset_ref, predicate, node))
        for distribution in self._distributions_of(dataset_ref):
            if (distribution, predicate, None) not in self.g:
                self.g.add((distribution, predicate, node))

    def _parse_license(self, row, dataset_dict, dataset_ref):
        if dataset_dict.get('license_id'):
            return  # dcat_us_3 matched a distribution licence already
        predicate = self._p(row)
        nodes = list(self.g.objects(dataset_ref, predicate))
        for distribution in self._distributions_of(dataset_ref):
            nodes += list(self.g.objects(distribution, predicate))
        register = lookups.license_register()
        for node in nodes:
            if isinstance(node, BNode):
                texts = [str(v) for v in self.g.objects(node,
                                                        self.DCT.identifier)]
                texts += [str(v) for v in self.g.objects(node, self.DCT.title)]
            else:
                texts = [str(node)]
            for text in texts:
                license_id = crosswalk.license_id_for(text, register, self.cw)
                if license_id:
                    dataset_dict['license_id'] = license_id
                    return
