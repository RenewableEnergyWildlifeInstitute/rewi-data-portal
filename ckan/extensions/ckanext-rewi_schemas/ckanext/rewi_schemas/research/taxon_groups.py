# encoding: utf-8
"""The taxon groups the Taxa filter is organised by (plain Python).

Every value of a record's ``rewi_taxa`` is placed in one group of
:data:`GROUPS`, a two-level hierarchy written as paths
(``Mammals/Bats``). A record is indexed with the paths of all its taxa and
their parents (``Mammals`` and ``Mammals/Bats``), so the Taxa filter can
offer a whole group as well as single species (search_params).

A value is classified, first match wins:

1. a group's own name or an alias (``Vegetation``, ``Biocrust``,
   ``Microclimate``): topics that are not species, recorded as a taxa value;
2. its genus, then any higher taxon named in the value, looked up in
   :data:`RANKS` (``Myotis lucifugus`` -> genus Myotis -> Bats);
3. otherwise :data:`UNCLASSIFIED`.

:data:`RANKS` covers the genera and families of wildlife-energy studies in
the United States and the classes and orders above them. A name it does
not know is listed under Unclassified; add its genus (or family) here.
"""
from typing import Dict, Iterable, List, Optional, Tuple

AMPHIBIANS = 'Amphibians'
BIRDS = 'Birds'
FISH = 'Fish'
INVERTEBRATES = 'Invertebrates'
BATS = 'Mammals/Bats'
MARINE_MAMMALS = 'Mammals/Marine Mammals'
TERRESTRIAL_MAMMALS = 'Mammals/Terrestrial Mammals'
REPTILES = 'Reptiles'
MICROCLIMATES = 'Microclimates'
SOILS = 'Soils and Biocrust'
VEGETATION = 'Vegetation'
UNCLASSIFIED = 'Unclassified'

#: Leaf groups in display order. Parents (``Mammals``) are implied by the
#: paths.
GROUPS: Tuple[str, ...] = (
    AMPHIBIANS, BIRDS, FISH, INVERTEBRATES, BATS, MARINE_MAMMALS,
    TERRESTRIAL_MAMMALS, REPTILES, MICROCLIMATES, SOILS, VEGETATION,
)

#: Group names and topic words recorded in place of a species.
ALIASES: Dict[str, str] = {
    'amphibians': AMPHIBIANS, 'birds': BIRDS, 'fish': FISH,
    'invertebrates': INVERTEBRATES, 'insects': INVERTEBRATES,
    'bats': BATS, 'marine mammals': MARINE_MAMMALS,
    'terrestrial mammals': TERRESTRIAL_MAMMALS, 'reptiles': REPTILES,
    'microclimate': MICROCLIMATES, 'microclimates': MICROCLIMATES,
    'soil': SOILS, 'soils': SOILS, 'biocrust': SOILS,
    'biological soil crust': SOILS, 'soils and biocrust': SOILS,
    'vegetation': VEGETATION, 'plants': VEGETATION,
}


def _ranks(group: str, names: str) -> Dict[str, str]:
    return {name: group for name in names.split()}


#: Genus, family, order, class or kingdom (lower case) -> group.
RANKS: Dict[str, str] = {}
for _group, _names in (
        (AMPHIBIANS, 'amphibia anura caudata urodela bufonidae ranidae '
                     'hylidae scaphiopodidae ambystomatidae plethodontidae '
                     'anaxyrus bufo lithobates rana pseudacris hyla '
                     'spea scaphiopus ambystoma plethodon'),
        (BIRDS, 'aves accipitriformes falconiformes strigiformes '
                'passeriformes galliformes anseriformes charadriiformes '
                'columbiformes apodiformes caprimulgiformes accipitridae '
                'falconidae strigidae tytonidae cathartidae phasianidae '
                'odontophoridae anatidae laridae scolopacidae charadriidae '
                'columbidae trochilidae corvidae passerellidae icteridae '
                'parulidae tyrannidae hirundinidae alaudidae laniidae '
                'mimidae aquila haliaeetus buteo accipiter circus falco '
                'cathartes gymnogyps bubo athene tyto strix otus '
                'centrocercus tympanuchus callipepla meleagris zenaida '
                'eremophila sturnella lanius corvus pica calcarius '
                'rhynchophanes spizella pooecetes ammodramus passerculus '
                'setophaga catharus regulus anas branta grus charadrius '
                'numenius selasphorus archilochus chordeiles phalaenoptilus'),
        (FISH, 'actinopterygii chondrichthyes salmoniformes cypriniformes '
               'salmonidae cyprinidae catostomidae centrarchidae '
               'oncorhynchus salmo salvelinus cyprinus catostomus '
               'micropterus lepomis acipenser'),
        (INVERTEBRATES, 'arthropoda insecta arachnida mollusca crustacea '
                        'annelida lepidoptera hymenoptera coleoptera diptera '
                        'odonata orthoptera hemiptera araneae apidae '
                        'nymphalidae danaus apis bombus'),
        (BATS, 'chiroptera vespertilionidae molossidae phyllostomidae '
               'mormoopidae lasiurus lasionycteris eptesicus myotis '
               'perimyotis tadarida nycticeius corynorhinus antrozous '
               'parastrellus leptonycteris choeronycteris eumops '
               'nyctinomops euderma idionycteris'),
        (MARINE_MAMMALS, 'cetacea sirenia phocidae otariidae odobenidae '
                         'balaenopteridae balaenidae delphinidae '
                         'phocoenidae physeteridae eschrichtiidae '
                         'monodontidae ziphiidae trichechidae eubalaena '
                         'balaenoptera megaptera physeter orcinus '
                         'tursiops delphinus phocoena eschrichtius '
                         'phoca mirounga zalophus callorhinus eumetopias '
                         'odobenus trichechus enhydra'),
        (TERRESTRIAL_MAMMALS, 'mammalia artiodactyla carnivora rodentia '
                              'lagomorpha cingulata didelphimorphia '
                              'eulipotyphla canidae felidae ursidae '
                              'mustelidae mephitidae procyonidae cervidae '
                              'bovidae antilocapridae suidae tayassuidae '
                              'leporidae sciuridae geomyidae heteromyidae '
                              'cricetidae dasypodidae didelphidae '
                              'soricidae antilocapra canis vulpes urocyon '
                              'lynx puma ursus taxidea mephitis spilogale '
                              'procyon bassariscus nasua odocoileus cervus '
                              'alces ovis bison sus pecari dicotyles lepus '
                              'sylvilagus brachylagus cynomys spermophilus '
                              'urocitellus ictidomys otospermophilus '
                              'tamias dipodomys peromyscus neotoma '
                              'thomomys dasypus didelphis sorex mustela '
                              'neovison lontra gulo martes'),
        (REPTILES, 'reptilia squamata testudines crocodylia viperidae '
                   'colubridae phrynosomatidae iguanidae teiidae '
                   'testudinidae emydidae kinosternidae crotalus sistrurus '
                   'pituophis masticophis coluber lampropeltis '
                   'phrynosoma sceloporus uta cnemidophorus aspidoscelis '
                   'dipsosaurus sauromalus gopherus terrapene chrysemys '
                   'trachemys kinosternon'),
        (SOILS, 'cyanobacteria bryophyta lecanoromycetes microcoleus '
                'nostoc collema syntrichia'),
        (VEGETATION, 'plantae tracheophyta magnoliopsida liliopsida '
                     'pinopsida poaceae asteraceae fabaceae chenopodiaceae '
                     'amaranthaceae cactaceae artemisia atriplex larrea '
                     'prosopis bouteloua bromus pascopyrum pseudoroegneria '
                     'achnatherum hesperostipa sporobolus aristida '
                     'opuntia yucca juniperus pinus quercus'),
):
    RANKS.update(_ranks(_group, _names))


def classify(value: Optional[str]) -> str:
    """The group path of one ``rewi_taxa`` value."""
    text = (value or '').strip()
    if not text:
        return UNCLASSIFIED
    alias = ALIASES.get(text.lower())
    if alias:
        return alias
    for word in text.replace(',', ' ').split():
        group = RANKS.get(word.lower())
        if group:
            return group
    return UNCLASSIFIED


def is_topic(value: Optional[str]) -> bool:
    """Whether the value names a group or topic rather than a taxon."""
    return (value or '').strip().lower() in ALIASES


def with_parents(path: str) -> List[str]:
    """``Mammals/Bats`` -> ``['Mammals', 'Mammals/Bats']``."""
    parts = path.split('/')
    return ['/'.join(parts[:i + 1]) for i in range(len(parts))]


def group_paths(values: Iterable[str]) -> List[str]:
    """Every group path (parents included) of a record's taxa."""
    paths: List[str] = []
    for value in values:
        for path in with_parents(classify(value)):
            if path not in paths:
                paths.append(path)
    return paths


def label(path: str) -> str:
    """The last part of a path: ``Mammals/Bats`` -> ``Bats``."""
    return path.rsplit('/', 1)[-1]


def order_key(path: str) -> Tuple[int, str]:
    """Paths in GROUPS order (parents before their children), Unclassified
    last."""
    for index, leaf in enumerate(GROUPS):
        if leaf == path or leaf.startswith(path + '/'):
            return (index, path)
    return (len(GROUPS), path)
