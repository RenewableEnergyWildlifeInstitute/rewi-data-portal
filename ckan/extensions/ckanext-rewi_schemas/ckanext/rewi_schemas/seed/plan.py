# encoding: utf-8
"""What ``ckan rewi-seed demo`` creates: the demo portal as plain data.

This module imports nothing from CKAN on purpose. Three consumers read it:

- ``seed.builder`` turns it into organizations, users, projects, papers,
  datasets, grants and requests (inside CKAN);
- ``tests/fixtures/generate_camtrap.py`` reads :data:`SYNTHETIC_STUDIES` to
  write the synthetic Camtrap DP files under ``seed/data/camtrap/``;
- the end-to-end suite (``tests/e2e``) loads this file by path to know the
  user names, the tier of every object and which states the 5/3 rule must
  release, so the expected outcomes and the seed can never drift apart.

Everything here is the release gate's world (architecture.md 15, risk 2):
one organization (alpha-energy) owns one object per tier through every
channel, and the matrix users stand in every relation to it: anonymous,
logged-in non-member, grantee, expired grantee, Viewer, Data Manager,
Administrator and sysadmin.
"""
import datetime
import os
from dataclasses import dataclass, field
from typing import (Dict, FrozenSet, Iterable, List, Optional, Sequence,
                    Set, Tuple)

PUBLIC = 'public'
META_ONLY = 'meta_only'
PRIVATE = 'private'
TIERS = (PUBLIC, META_ONLY, PRIVATE)

#: Each tier's one licence (client decision 2026-12-11, architecture.md 15),
#: set by the portal from the tier: rewi.access.public_license_id,
#: meta_only_license_id and private_license_id (ckan/config/licenses.json).
PUBLIC_LICENSE = 'cc-by-sa'
META_ONLY_LICENSE = 'rewi-restricted-grant'
PRIVATE_LICENSE = 'rewi-hidden'

#: The 5/3 disclosure rule (rewi.insights.min_studies / min_owners). The
#: synthetic studies below are laid out for these values; :func:`released`
#: recomputes the outcome for any others.
MIN_STUDIES = 5
MIN_OWNERS = 3

CAMTRAP = 'camtrap_dp_1_0_2'
MOVEMENT = 'rewi_movement_v1'
FACILITY = 'rewi_facility_v1'
OPERATIONS = 'rewi_operations_v1'
OBSERVATIONAL = 'rewi_observational_1_0_0'
UNVALIDATED = 'unvalidated'
#: Every package type shipped in v1 (architecture.md 4.4); each one's
#: example/ data is seeded at least once.
SHIPPED_TYPES = (CAMTRAP, MOVEMENT, FACILITY, OPERATIONS, OBSERVATIONAL)


@dataclass(frozen=True)
class Org:
    name: str
    title: str
    description: str


@dataclass(frozen=True)
class User:
    name: str
    fullname: str
    #: org name -> CKAN capacity (admin = Administrator, editor = Data
    #: Manager, member = Viewer; architecture.md 6.2)
    memberships: Tuple[Tuple[str, str], ...] = ()
    sysadmin: bool = False

    @property
    def email(self) -> str:
        # example.org is reserved (RFC 2606): demo mail never reaches anyone.
        return '{}@example.org'.format(self.name.replace('_', '.'))

    def role_in(self, org: str) -> Optional[str]:
        return dict(self.memberships).get(org)


@dataclass(frozen=True)
class Resource:
    """One file. ``source`` says where its bytes come from:

    - ``example:<type_key>/<file>``: the shipped package type's example/;
    - ``data:<path>``: a file under ``seed/data/`` (synthetic studies, the
      confidential facility register);
    - ``pdf:<title>``: a small generated PDF;
    - ``link:<url>``: no file, an external link (harvested records only).
    """
    name: str
    source: str
    role: Optional[str] = None
    format: str = 'CSV'
    description: str = ''

    @property
    def is_link(self) -> bool:
        return self.source.startswith('link:')


@dataclass(frozen=True)
class Project:
    name: str
    title: str
    org: str
    tier: str = PUBLIC
    notes: str = ''
    partner_orgs: Tuple[str, ...] = ()
    #: (user name, project role)
    members: Tuple[Tuple[str, str], ...] = ()
    facilities: Tuple[str, ...] = ()
    resources: Tuple[Resource, ...] = ()
    status: str = 'active'
    start_date: str = '2023-01-01'
    principal_investigator: str = ''


@dataclass(frozen=True)
class Paper:
    name: str
    title: str
    org: str
    doi: str
    year: str
    journal: str
    authors: Tuple[Tuple[str, str], ...]  # (name, affiliation)
    notes: str = ''
    open_access: bool = False
    projects: Tuple[str, ...] = ()
    datasets: Tuple[str, ...] = ()
    taxa: Tuple[str, ...] = ()
    resources: Tuple[Resource, ...] = ()


@dataclass(frozen=True)
class Dataset:
    name: str
    title: str
    org: str
    tier: str
    package_type: str
    project: Optional[str]
    states: Tuple[str, ...]
    resources: Tuple[Resource, ...]
    notes: str = ''
    allow_aggregate_use: bool = False
    facilities: Tuple[str, ...] = ()
    taxa: Tuple[str, ...] = ()
    temporal: Tuple[str, str] = ('2024-03-01', '2024-04-30')
    harvest_source: Optional[str] = None
    #: Facility technology the dataset ends up with once the Warehouse has
    #: resolved its facilities ('unknown' when it has none). The mart cells
    #: of the 5/3 rule are state x package type x technology.
    technology_after_load: str = 'unknown'
    #: Part of the access matrix (tests/e2e/expected_matrix.yaml).
    matrix: bool = False
    #: Whether the package passes validation. The example datasets include
    #: packages broken on purpose; seed/tests/test_examples.py checks both
    #: outcomes with the portal's own package validation.
    expect_valid: bool = True
    #: Under embargo until this date (``rewi_embargo_until``, architecture.md
    #: 6.7), with an optional note for colleagues.
    embargo_until: Optional[str] = None
    embargo_reason: Optional[str] = None

    @property
    def embargoed(self) -> bool:
        """Under embargo today (UTC): it ends at 00:00 UTC on the date."""
        return self.embargo_until is not None and \
            datetime.datetime.now(datetime.timezone.utc).date() < \
            datetime.date.fromisoformat(self.embargo_until)

    @property
    def license_id(self) -> str:
        if self.harvest_source:
            # Harvested records keep the source's licence (architecture.md 9).
            return 'notspecified'
        return {PUBLIC: PUBLIC_LICENSE, META_ONLY: META_ONLY_LICENSE,
                PRIVATE: PRIVATE_LICENSE}[self.tier]

    @property
    def aggregate_ok(self) -> bool:
        """Contributed to the Evidence Warehouse (client decision
        2026-12-14: Public data and facility registers always, every other
        tier only after the owner ticks "Contribute")."""
        return (self.tier == PUBLIC or self.package_type == FACILITY
                or self.allow_aggregate_use)

    @property
    def loaded(self) -> bool:
        """Loaded into the Evidence Warehouse once validated: contributed,
        valid, not under embargo and of a warehoused type (not unvalidated,
        not harvested). Only loaded datasets count in the logged-in
        aggregates (architecture.md 6.7)."""
        return (self.aggregate_ok and self.expect_valid
                and not self.embargoed
                and self.package_type in SHIPPED_TYPES
                and not self.harvest_source)

    @property
    def study_id(self) -> str:
        """Client-question 2 default, decided by the lead: a study is the
        dataset's research project, or the dataset when it has none."""
        return self.project or self.name


@dataclass(frozen=True)
class Grant:
    """A META-ONLY grant, approved by ``decided_by``. ``expired`` grants are
    approved normally and then moved into the past (the API refuses an
    expiry date that is not in the future)."""
    user: str
    package: str
    decided_by: str
    expired: bool = False
    days: int = 90


@dataclass(frozen=True)
class AccessRequest:
    user: str
    package: str
    intended_use: str


@dataclass(frozen=True)
class MembershipRequest:
    user: str
    org: str
    role: str
    message: str


@dataclass(frozen=True)
class Study:
    """One synthetic camera-trap study (one dataset, one project)."""
    key: str
    state: str
    org: str
    tier: str = PUBLIC
    allow_aggregate_use: bool = False

    @property
    def dataset_name(self) -> str:
        return 'synthetic-camtrap-{}'.format(self.key)

    @property
    def aggregate_ok(self) -> bool:
        return self.tier == PUBLIC or self.allow_aggregate_use

    @property
    def project_name(self) -> Optional[str]:
        """None for a Private study: Private datasets cannot join research
        projects (client decision 2026-12-14, architecture.md 7.2)."""
        if self.tier == PRIVATE:
            return None
        return 'synthetic-study-{}'.format(self.key)


# -- organizations and people -----------------------------------------------

ALPHA, BETA, GAMMA, LIBRARY = ('alpha-energy', 'beta-wildlife',
                               'gamma-consulting', 'rewi-library')

ORGS = (
    Org(ALPHA, 'Alpha Energy',
        'Demo utility-scale solar and wind developer. Owns one object of '
        'every access tier, used by the access-matrix tests.'),
    Org(BETA, 'Beta Wildlife',
        'Demo wildlife research group: movement and plot-survey data.'),
    Org(GAMMA, 'Gamma Consulting',
        'Demo environmental consultancy contributing camera-trap studies.'),
    Org(LIBRARY, 'REWI Library',
        'Sysadmin-owned organization for papers imported into the portal '
        '(architecture.md 7.2), and the demo harvested record.'),
)

SYSADMIN = 'sysadmin_rewi'
ADMIN_ALPHA, MANAGER_ALPHA, VIEWER_ALPHA = ('admin_alpha', 'manager_alpha',
                                            'viewer_alpha')
ADMIN_BETA, MANAGER_BETA = 'admin_beta', 'manager_beta'
OUTSIDER = 'outsider'

USERS = (
    User(SYSADMIN, 'REWI Sysadmin (demo)', sysadmin=True),
    User(ADMIN_ALPHA, 'Avery Admin (Alpha)', ((ALPHA, 'admin'),)),
    User(MANAGER_ALPHA, 'Morgan Manager (Alpha)', ((ALPHA, 'editor'),)),
    User(VIEWER_ALPHA, 'Val Viewer (Alpha)', ((ALPHA, 'member'),)),
    User(ADMIN_BETA, 'Blake Admin (Beta)', ((BETA, 'admin'),)),
    User(MANAGER_BETA, 'Bailey Manager (Beta)', ((BETA, 'editor'),)),
    User(OUTSIDER, 'Olive Outsider', ()),
)


# -- showcase projects and papers -------------------------------------------

PROJECT_PUBLIC = 'demo-project-public'
PROJECT_META_ONLY = 'demo-project-meta-only'
#: Projects are Public or Restricted Access, never Private (client decision
#: 2026-12-14); the seed's former demo-project-private is gone.
PROJECT_TIERS = (PUBLIC, META_ONLY)

SHOWCASE_PROJECTS = (
    Project(PROJECT_PUBLIC, 'Concho Valley solar wildlife monitoring (demo)',
            ALPHA, PUBLIC,
            notes='Camera traps inside and around a fenced solar array in '
                  'west Texas, with facility characteristics and an '
                  'operations schedule. Demo project.',
            partner_orgs=(GAMMA,),
            members=((ADMIN_ALPHA, 'PI'), (MANAGER_ALPHA, 'Data Manager')),
            facilities=('SOL-TX-0042',),
            resources=(Resource('Field protocol', 'pdf:Concho Valley field '
                                'protocol', format='PDF'),),
            principal_investigator='Avery Admin'),
    Project(PROJECT_META_ONLY, 'Shirley Basin wind and pronghorn (demo)',
            ALPHA, META_ONLY,
            notes='Pronghorn GPS collars at a Wyoming wind facility, and '
                  'desert tortoise transect surveys at a partner\'s '
                  'California solar site. Demo project.',
            partner_orgs=(BETA,),
            members=((ADMIN_BETA, 'Co-I'), (MANAGER_BETA, 'Field Lead')),
            facilities=('WND-WY-0007',),
            resources=(Resource('Collaring protocol', 'pdf:Shirley Basin '
                                'collaring protocol', format='PDF'),),
            principal_investigator='Blake Admin'),
)

PAPER_OPEN_ACCESS = 'demo-paper-open-access'

PAPERS = (
    Paper(PAPER_OPEN_ACCESS,
          'Wildlife use of a fenced solar facility in west Texas (demo)',
          LIBRARY, doi='10.5555/rewi.demo.0001', year='2025',
          journal='Journal of Demo Ecology',
          authors=(('Avery Admin', 'Alpha Energy'),
                   ('Grace Gamma', 'Gamma Consulting')),
          notes='Open-access demo paper with its PDF attached.',
          open_access=True, projects=(PROJECT_PUBLIC,),
          datasets=('demo-camtrap-public',),
          taxa=('Sylvilagus floridanus', 'Canis latrans'),
          resources=(Resource('Article PDF', 'pdf:Wildlife use of a fenced '
                              'solar facility', format='PDF'),)),
    Paper('demo-paper-pronghorn-wind',
          'Pronghorn movement around wind turbines (demo)', BETA,
          doi='10.5555/rewi.demo.0002', year='2024',
          journal='Demo Wildlife Management',
          authors=(('Blake Admin', 'Beta Wildlife'),),
          projects=(PROJECT_META_ONLY,), datasets=('demo-movement',),
          taxa=('Antilocapra americana',)),
    Paper('demo-paper-solar-review',
          'A review of wildlife interactions with solar energy (demo)',
          LIBRARY, doi='10.5555/rewi.demo.0003', year='2023',
          journal='Demo Reviews in Energy and Environment',
          authors=(('Robin Reviewer', 'Renewable Energy Wildlife '
                    'Institute'),)),
    Paper('demo-paper-synthesis',
          'Camera-trap synthesis across six states (demo)', GAMMA,
          doi='10.5555/rewi.demo.0004', year='2026',
          journal='Journal of Demo Ecology',
          authors=(('Grace Gamma', 'Gamma Consulting'),
                   ('Avery Admin', 'Alpha Energy')),
          projects=('synthetic-study-tx-01', 'synthetic-study-ca-01'),
          datasets=('synthetic-camtrap-tx-01', 'synthetic-camtrap-ca-01')),
)


# -- datasets: one per tier, every shipped type, plus the R9 cases ----------

def _example(type_key: str, *roles_files: Tuple[str, str]) -> Tuple[
        Resource, ...]:
    return tuple(Resource(role, 'example:{}/{}'.format(type_key, filename),
                          role=role)
                 for role, filename in roles_files)


CAMTRAP_EXAMPLE = _example(CAMTRAP, ('deployments', 'deployments.csv'),
                           ('media', 'media.csv'),
                           ('observations', 'observations.csv'))

#: The access-matrix datasets: the Camtrap DP example in each tier, all owned
#: by alpha-energy (architecture.md 15, risk 2).
MATRIX_DATASETS = {
    PUBLIC: 'demo-camtrap-public',
    META_ONLY: 'demo-camtrap-meta-only',
    PRIVATE: 'demo-camtrap-private',
}
MATRIX_PROJECTS = {
    PUBLIC: PROJECT_PUBLIC,
    META_ONLY: PROJECT_META_ONLY,
}
UNVALIDATED_DATASET = 'demo-unvalidated-pdf'
#: Contributed but under embargo until 2031-12-31 (client decision
#: 2026-12-15): shown on alpha-energy's dashboard under "Embargoes", never
#: loaded before the date. Not part of the access matrix.
EMBARGOED_DATASET = 'demo-camtrap-embargoed'
EMBARGO_UNTIL = '2031-12-31'
HARVESTED_DATASET = 'demo-harvested-record'
HARVEST_SOURCE = 'https://data.example.gov/data.json'

SHOWCASE_DATASETS = (
    Dataset(MATRIX_DATASETS[PUBLIC],
            'Concho Valley camera traps, spring 2024 (demo, public)', ALPHA,
            PUBLIC, CAMTRAP, PROJECT_PUBLIC, ('TX',), CAMTRAP_EXAMPLE,
            notes='The Camtrap DP 1.0.2 example, published openly.',
            taxa=('Sylvilagus floridanus', 'Odocoileus virginianus',
                  'Canis latrans'),
            technology_after_load='solar_pv', matrix=True),
    Dataset(MATRIX_DATASETS[META_ONLY],
            'Concho Valley camera traps, spring 2024 '
            '(demo, Restricted Access)',
            ALPHA, META_ONLY, CAMTRAP, PROJECT_PUBLIC, ('TX',),
            CAMTRAP_EXAMPLE,
            notes='The Camtrap DP example as Restricted Access data: files on '
                  'request to Alpha Energy. outsider holds an active grant, '
                  'manager_beta an expired one, admin_beta a pending '
                  'request.',
            technology_after_load='solar_pv', matrix=True),
    Dataset(MATRIX_DATASETS[PRIVATE],
            'Concho Valley camera traps, spring 2024 (demo, private)', ALPHA,
            PRIVATE, CAMTRAP, None, ('TX',), CAMTRAP_EXAMPLE,
            notes='The Camtrap DP example kept private to Alpha Energy. '
                  'Private data cannot join a research project.',
            technology_after_load='solar_pv', matrix=True),
    Dataset(EMBARGOED_DATASET,
            'Concho Valley camera traps, spring 2024 '
            '(demo, Restricted Access, under embargo)',
            ALPHA, META_ONLY, CAMTRAP, PROJECT_PUBLIC, ('TX',),
            CAMTRAP_EXAMPLE,
            notes='The Camtrap DP example as Restricted Access data, '
                  'contributed to the Evidence Warehouse but under embargo '
                  'until {}: the Warehouse loads it only once the embargo '
                  'ends.'.format(EMBARGO_UNTIL),
            allow_aggregate_use=True,
            embargo_until=EMBARGO_UNTIL,
            embargo_reason='Paper under review (demo)',
            technology_after_load='solar_pv'),
    Dataset('demo-facilities', 'Facility register (demo)', ALPHA, PUBLIC,
            FACILITY, PROJECT_PUBLIC, ('TX', 'WY'),
            _example(FACILITY, ('facilities', 'facilities.csv'),
                     ('characteristics', 'characteristics.csv'),
                     ('infrastructure', 'infrastructure.csv')),
            notes='Two public facilities: SOL-TX-0042 and WND-WY-0007.',
            facilities=('SOL-TX-0042', 'WND-WY-0007'),
            temporal=('2019-11-01', '2024-12-31'),
            technology_after_load='mixed'),
    Dataset('demo-facility-confidential',
            'Confidential facility register (demo)', BETA, META_ONLY,
            FACILITY, PROJECT_META_ONLY, ('CA',),
            (Resource('facilities', 'data:facility_confidential/'
                      'facilities.csv', role='facilities'),
             Resource('characteristics', 'data:facility_confidential/'
                      'characteristics.csv', role='characteristics')),
            notes='One facility loaded from Restricted Access data, so the '
                  'Warehouse marks it location_confidential '
                  '(architecture.md 6.6).',
            facilities=('SOL-CA-0103',),
            temporal=('2022-05-01', '2024-12-31'),
            technology_after_load='solar_pv'),
    Dataset('demo-movement', 'Pronghorn GPS collars, Shirley Basin (demo)',
            BETA, META_ONLY, MOVEMENT, PROJECT_META_ONLY, ('WY',),
            _example(MOVEMENT, ('reference-data', 'reference-data.csv'),
                     ('gps', 'gps.csv')),
            notes='The movement example, as Restricted Access data '
                  'contributed to the Evidence Warehouse.',
            # Contributed, so the Warehouse holds the movement example
            # (facility dossier of WND-WY-0007).
            allow_aggregate_use=True,
            facilities=('WND-WY-0007',), taxa=('Antilocapra americana',),
            temporal=('2023-02-14', '2023-09-30'),
            technology_after_load='wind_onshore'),
    Dataset('demo-operations', 'Operations schedule (demo)', ALPHA, PUBLIC,
            OPERATIONS, PROJECT_PUBLIC, ('TX', 'WY'),
            _example(OPERATIONS, ('schedule', 'schedule.csv')),
            notes='Curtailment, mowing and maintenance events.',
            # Curtailment for bats and eagles, mowing (vegetation), and a
            # lizard of the solar site: one taxon group each, so the Taxa
            # filter's hierarchy has more than mammals in the demo.
            taxa=('Lasiurus cinereus', 'Lasionycteris noctivagans',
                  'Aquila chrysaetos', 'Phrynosoma cornutum',
                  'Vegetation'),
            facilities=('SOL-TX-0042', 'WND-WY-0007'),
            temporal=('2023-05-02', '2023-09-30'),
            technology_after_load='mixed'),
    Dataset('demo-solar-tortoise',
            'Desert tortoise transect surveys (demo, REWI Observational)', BETA,
            META_ONLY, OBSERVATIONAL, PROJECT_META_ONLY, ('CA',),
            # The standards' example, without its header-only optional
            # files. Survey effort lives in surveys.csv.
            _example(OBSERVATIONAL, ('sites', 'sites.csv'),
                     ('site_facilities', 'site_facilities.csv'),
                     ('taxa', 'taxa.csv'), ('sampling_locations', 'sampling_locations.csv'),
                     ('sampling_location_dimensions', 'sampling_location_dimensions.csv'),
                     ('surveys', 'surveys.csv'),
                     ('survey_covariates', 'survey_covariates.csv'),
                     ('observations', 'observations.csv')),
            notes='The REWI Observational example (one transect, '
                  'one double-observer survey), as Restricted Access data '
                  'contributed to the Evidence Warehouse: this type cannot '
                  'be Public (protected fields).',
            # Contributed, so the Warehouse holds survey rows at the
            # confidential facility SOL-CA-0103.
            allow_aggregate_use=True,
            facilities=('SOL-CA-0103',), taxa=('Gopherus agassizii',),
            temporal=('2023-03-02', '2023-03-02'),
            technology_after_load='solar_pv'),
    Dataset(UNVALIDATED_DATASET, 'Site photographs and field notes (demo, '
            'unvalidated)', GAMMA, PUBLIC, UNVALIDATED, PROJECT_PUBLIC,
            ('CA',),
            (Resource('Field notes', 'pdf:Field notes', format='PDF',
                      description='A scanned notebook: not a data '
                                  'package.'),),
            notes='Not a data package: shown with the R9 warning, stored '
                  'as a file only (R10).',
            temporal=('2024-05-01', '2024-05-31')),
    Dataset(HARVESTED_DATASET, 'Bat acoustic survey 2022 (demo, harvested)',
            LIBRARY, PUBLIC, UNVALIDATED, None, ('NM',),
            (Resource('Survey results', 'link:https://data.example.gov/'
                      'files/bat-acoustic-2022.csv'),),
            notes='A record shaped like one the DCAT harvester creates: '
                  'metadata only, link-only resource, source licence.',
            harvest_source=HARVEST_SOURCE,
            temporal=('2022-06-01', '2022-09-30')),
)


# -- example datasets: valid and broken packages ---------------------------

PROJECT_EXAMPLES = 'demo-project-example-datasets'

EXAMPLE_PROJECTS = (
    Project(PROJECT_EXAMPLES, 'Example datasets: valid and broken packages '
            '(demo)', BETA, PUBLIC,
            notes='Camera-trap and REWI Observational packages that show '
                  'what the portal\'s validation accepts and what it '
                  'reports. The data are invented, generated by '
                  'tests/fixtures/generate_examples.py. Demo project.',
            partner_orgs=(GAMMA,),
            members=((ADMIN_BETA, 'PI'), (MANAGER_BETA, 'Data Manager')),
            start_date='2024-01-01', principal_investigator='Blake Admin'),
)

EXAMPLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'data', 'examples')
EXAMPLE_CAMTRAP_ROLES = ('deployments', 'media', 'observations')
EXAMPLE_SOLAR_ROLES = (
    'sites', 'site_facilities', 'taxa', 'sampling_locations', 'sampling_location_dimensions',
    'sampling_location_facilities', 'sampling_location_solar_arrays', 'sampling_location_habitats',
    'sampling_location_management', 'sampling_location_groups', 'surveys', 'survey_covariates',
    'observations', 'opportunistic_observations')


def _example_files(name: str, roles: Sequence[str]) -> Tuple[Resource, ...]:
    """The roles of ``seed/data/examples/<name>/`` that have a file."""
    return tuple(
        Resource(role, 'data:examples/{}/{}.csv'.format(name, role),
                 role=role) for role in roles
        if os.path.isfile(os.path.join(EXAMPLES_DIR, name, role + '.csv')))


def _example_project(tier: str) -> Optional[str]:
    """The example datasets' project, except for Private ones: Private
    datasets cannot join research projects."""
    return None if tier == PRIVATE else PROJECT_EXAMPLES


def _camtrap_example(name: str, title: str, tier: str, state: str,
                     notes: str, temporal: Tuple[str, str],
                     taxa: Tuple[str, ...] = (),
                     expect_valid: bool = True) -> Dataset:
    return Dataset(name, title, GAMMA, tier, CAMTRAP,
                   _example_project(tier), (state,), _example_files(name, EXAMPLE_CAMTRAP_ROLES),
                   notes=notes, taxa=taxa, temporal=temporal,
                   expect_valid=expect_valid)


def _solar_example(name: str, title: str, tier: str, state: str, notes: str,
                   temporal: Tuple[str, str], taxa: Tuple[str, ...] = (),
                   expect_valid: bool = True) -> Dataset:
    return Dataset(name, title, BETA, tier, OBSERVATIONAL,
                   _example_project(tier), (state,),
                   _example_files(name, EXAMPLE_SOLAR_ROLES), notes=notes,
                   taxa=taxa, temporal=temporal, expect_valid=expect_valid)


EXAMPLE_DATASETS = (
    _camtrap_example(
        'demo-camtrap-nv-kit-fox',
        'Kit fox den cameras at a Nevada solar site (demo)', PUBLIC, 'NV',
        'Camtrap DP 1.0.2: three cameras on kit fox dens, two inside the '
        'array and one reference den. Passes validation.',
        ('2024-09-03', '2024-10-08'),
        taxa=('Vulpes macrotis', 'Canis latrans',
              'Ammospermophilus leucurus', 'Lepus californicus')),
    _camtrap_example(
        'demo-camtrap-ut-pronghorn',
        'Pronghorn at water points, Utah wind facility (demo)', META_ONLY,
        'UT',
        'Camtrap DP 1.0.2: three cameras at water points and a culvert '
        'inside a wind facility, and one reference water point. Passes '
        'validation.', ('2024-06-10', '2024-07-08'),
        taxa=('Antilocapra americana', 'Odocoileus hemionus',
              'Canis latrans', 'Lepus californicus')),
    _camtrap_example(
        'demo-camtrap-invalid-values',
        'Fence-gap cameras with data-entry errors (demo, fails validation)',
        PRIVATE, 'TX',
        'Camtrap DP 1.0.2 with mistakes in single values: a latitude of '
        '133, an observationType of "mammal", a count of 0 and a timestamp '
        'without a UTC offset. Validation reports each one.',
        ('2024-05-01', '2024-05-22'), expect_valid=False),
    _camtrap_example(
        'demo-camtrap-invalid-links',
        'Culvert cameras with a missing deployment (demo, fails validation)',
        PRIVATE, 'TX',
        'Camtrap DP 1.0.2 whose deployment dep-st-02 was deleted after its '
        'media and observations were exported, and one observation names '
        'an image that is not in media. Each file is valid on its own; the '
        'package check reports the broken links.',
        ('2024-05-01', '2024-05-22'), expect_valid=False),
    _solar_example(
        'demo-solar-mn-pollinators',
        'Pollinator transects in a Minnesota solar array (demo)', META_ONLY,
        'MN',
        'REWI Observational 1.0.0: paired transects in a pollinator '
        'planting and in restored prairie, with habitat classes, management '
        'periods (prescribed fire and mowing), globe temperatures under the '
        'panels and between rows, and several behaviours per observation. '
        'Passes validation.', ('2024-07-09', '2024-08-06'),
        taxa=('Danaus plexippus', 'Bombus impatiens', 'Apis mellifera',
              'Colias philodice')),
    _solar_example(
        'demo-solar-ca-lizards',
        'Lizard plots under panels and between rows, Mojave (demo)',
        META_ONLY, 'CA',
        'REWI Observational 1.0.0: fixed-area plots in three blocks, '
        'one under the panels and one between rows in each; double-observer '
        'surveys, one partial survey and an opportunistic desert tortoise. '
        'Passes validation.', ('2024-05-14', '2024-06-11'),
        taxa=('Uta stansburiana', 'Dipsosaurus dorsalis',
              'Aspidoscelis tigris', 'Gopherus agassizii')),
    _solar_example(
        'demo-solar-il-grassland-birds',
        'Grassland bird point counts, Illinois solar site (demo)', META_ONLY,
        'IL',
        'REWI Observational 1.0.0: point counts with distances and '
        'one-minute intervals at clustered points in an array and a '
        'hayfield reference. Passes validation.',
        ('2024-06-04', '2024-06-25'),
        taxa=('Ammodramus savannarum', 'Sturnella magna', 'Spiza americana',
              'Agelaius phoeniceus')),
    _solar_example(
        'demo-solar-invalid-values',
        'Pollinator transects with data-entry errors (demo, fails '
        'validation)', PRIVATE, 'MN',
        'The Minnesota package with mistakes in single values: a behaviour '
        'list with a space ("flying; nectaring"), a behaviour and a '
        'management method that are not in their lists, a habitat class of '
        '"grassland", proportionSearched 1.5 and a unit "oktas".',
        ('2024-07-09', '2024-08-06'), expect_valid=False),
    _solar_example(
        'demo-solar-invalid-links',
        'Lizard plots with broken links (demo, fails validation)', PRIVATE,
        'CA',
        'The Mojave package with a survey at a location that does not exist, '
        'an observation of a species missing from taxa, a group row for an '
        'unknown location and a survey without its required primary '
        'observer.', ('2024-05-14', '2024-06-11'), expect_valid=False),
)


# -- synthetic camera-trap studies: the 5/3 rule ----------------------------

def _studies(state: str, *owners: Tuple[str, str, bool]) -> List[Study]:
    return [Study('{}-{:02d}'.format(state.lower(), i + 1), state, org, tier,
                  aggregate)
            for i, (org, tier, aggregate) in enumerate(owners)]


_PUB = PUBLIC
#: 28 studies in 6 states from 4 owners. Exactly two states are released at
#: 5 studies / 3 owners (see :data:`EXPECTED_RELEASED`); each suppressed
#: state fails for a different reason.
SYNTHETIC_STUDIES: Tuple[Study, ...] = tuple(
    # TX: 6 studies, 3 owners -> released.
    _studies('TX', (ALPHA, _PUB, False), (ALPHA, _PUB, False),
             (BETA, _PUB, False), (BETA, _PUB, False),
             (GAMMA, _PUB, False), (GAMMA, _PUB, False))
    # CA: 5 studies, 4 owners -> released, but only because Alpha contributes
    # its Restricted Access study to the Evidence Warehouse.
    + _studies('CA', (ALPHA, META_ONLY, True), (BETA, _PUB, False),
               (GAMMA, _PUB, False), (LIBRARY, _PUB, False),
               (BETA, _PUB, False))
    # WY: 4 studies, 4 owners -> suppressed (too few studies).
    + _studies('WY', (ALPHA, _PUB, False), (BETA, _PUB, False),
               (GAMMA, _PUB, False), (LIBRARY, _PUB, False))
    # CO: 6 studies, 2 owners -> suppressed (too few owners).
    + _studies('CO', (ALPHA, _PUB, False), (ALPHA, _PUB, False),
               (ALPHA, _PUB, False), (BETA, _PUB, False),
               (BETA, _PUB, False), (BETA, _PUB, False))
    # AZ: 5 studies, 4 owners, but one is META-ONLY without opt-in and one
    # Private, neither contributed, leaving 3 studies -> suppressed.
    + _studies('AZ', (ALPHA, _PUB, False), (BETA, _PUB, False),
               (GAMMA, _PUB, False), (BETA, META_ONLY, False),
               (LIBRARY, PRIVATE, False))
    # NM: 2 studies, 2 owners -> suppressed.
    + _studies('NM', (GAMMA, _PUB, False), (LIBRARY, _PUB, False))
)

SYNTHETIC_STATES = ('TX', 'CA', 'WY', 'CO', 'AZ', 'NM')
EXPECTED_RELEASED: FrozenSet[str] = frozenset({'TX', 'CA'})
EXPECTED_SUPPRESSED: FrozenSet[str] = frozenset(SYNTHETIC_STATES) - \
    EXPECTED_RELEASED

CAMTRAP_ROLES = ('deployments', 'media', 'observations')


#: State -> (landscape and facility type, the question the study asks).
#: The demo project descriptions; the data itself is synthetic.
STUDY_SETTINGS = {
    'TX': ('utility-scale solar arrays in the mesquite grasslands of west '
           'Texas',
           'whether mid-sized carnivores and deer use the vegetated rows '
           'inside the fence as much as the surrounding rangeland'),
    'NM': ('solar facilities on Chihuahuan Desert scrub in southern New '
           'Mexico',
           'how pronghorn, kit fox and coyote move around perimeter fencing '
           'and whether wildlife-permeable gaps are used'),
    'AZ': ('photovoltaic plants on Sonoran Desert flats in Arizona',
           'which species shelter under panel rows in summer heat, and '
           'how detection rates change between day and night'),
    'CA': ('large solar projects in the Mojave Desert of California',
           'the response of desert kit fox, coyote and black-tailed '
           'jackrabbit to construction and the first operating season'),
    'CO': ('wind farms on shortgrass prairie in eastern Colorado',
           'whether mule deer, elk and carnivores avoid turbine pads and '
           'access roads, compared with nearby control sites'),
    'WY': ('wind energy facilities in Wyoming sagebrush steppe',
           'pronghorn and mule deer use of sagebrush around turbines and '
           'whether avoidance fades in later years of operation'),
}


def _study_notes(study: Study) -> str:
    setting, question = STUDY_SETTINGS[study.state]
    return ('A camera-trap survey of medium and large mammals at {} '
            '({}). Cameras ran from April to June 2024 at stations inside '
            'the facility and at paired reference sites, to ask {}.\n\n'
            'The results feed the REWI evidence base on how wildlife '
            'responds to renewable energy development. Demo project: the '
            'detections are synthetic, generated by '
            'tests/fixtures/generate_camtrap.py (seed "{}").').format(
                setting, study.key.upper(), question, study.key)


def _study_partner(study: Study) -> Tuple[str, ...]:
    """One partner organization, other than the lead, for each study."""
    partners = [o for o in (BETA, GAMMA, ALPHA) if o != study.org]
    return (partners[int(study.key[-2:]) % len(partners)],)


def synthetic_project(study: Study) -> Project:
    return Project(study.project_name,
                   'Synthetic camera-trap study {} (demo)'.format(
                       study.key.upper()), study.org, PUBLIC,
                   notes=_study_notes(study),
                   partner_orgs=_study_partner(study),
                   start_date='2024-04-01', status='complete')


def synthetic_dataset(study: Study) -> Dataset:
    resources = tuple(
        Resource(role, 'data:camtrap/{}/{}.csv'.format(study.key, role),
                 role=role) for role in CAMTRAP_ROLES)
    tier_note = {PUBLIC: 'published openly',
                 META_ONLY: 'Restricted Access',
                 PRIVATE: 'private'}[study.tier]
    return Dataset(study.dataset_name,
                   'Synthetic camera traps {} (demo, {})'.format(
                       study.key.upper(), tier_note),
                   study.org, study.tier, CAMTRAP, study.project_name,
                   (study.state,), resources,
                   notes='Synthetic Camtrap DP study for the 5/3 '
                         'disclosure rule. {}.'.format(
                             'Contributed to the Evidence Warehouse'
                             if study.aggregate_ok else
                             'Not contributed to the Evidence Warehouse'),
                   allow_aggregate_use=study.allow_aggregate_use,
                   temporal=('2024-04-01', '2024-06-30'))


# -- access state -----------------------------------------------------------

GRANTS = (
    Grant(OUTSIDER, MATRIX_DATASETS[META_ONLY], MANAGER_ALPHA),
    Grant(MANAGER_BETA, MATRIX_DATASETS[META_ONLY], ADMIN_ALPHA,
          expired=True),
)
ACCESS_REQUESTS = (
    AccessRequest(ADMIN_BETA, MATRIX_DATASETS[META_ONLY],
                  'Comparing wildlife use of solar arrays with our wind '
                  'sites (demo request).'),
)
MEMBERSHIP_REQUESTS = (
    MembershipRequest(OUTSIDER, BETA, 'member',
                      'I would like to help with the pronghorn analysis '
                      '(demo request).'),
)

#: Expected facilities in core.facility: code -> location_confidential.
FACILITIES = {'SOL-TX-0042': False, 'WND-WY-0007': False,
              'SOL-CA-0103': True}


# -- the whole plan ---------------------------------------------------------

def projects() -> Tuple[Project, ...]:
    return SHOWCASE_PROJECTS + EXAMPLE_PROJECTS + tuple(
        synthetic_project(s) for s in SYNTHETIC_STUDIES if s.project_name)


def datasets() -> Tuple[Dataset, ...]:
    return SHOWCASE_DATASETS + EXAMPLE_DATASETS + tuple(
        synthetic_dataset(s) for s in SYNTHETIC_STUDIES)


def package_names() -> List[str]:
    """Every package the seed owns, in creation order (projects first:
    datasets and papers link to them)."""
    return ([p.name for p in projects()] + [d.name for d in datasets()]
            + [p.name for p in PAPERS])


def user(name: str) -> User:
    return next(u for u in USERS if u.name == name)


def dataset(name: str) -> Dataset:
    return next(d for d in datasets() if d.name == name)


# -- the 5/3 rule, written out independently of the mart SQL ----------------

Cell = Tuple[str, str, str]  # (state, package type, technology)


def cells(items: Iterable[Dataset], after_load: bool = True
          ) -> Dict[Cell, Tuple[Set[str], Set[str]]]:
    """``{(state, package_type, technology): (studies, owners)}`` over the
    datasets that count for logged-in aggregates (mart
    state_summary_registered): contributed and loaded (:attr:`Dataset
    .loaded`). ``after_load=False`` counts them with every technology
    'unknown', as if no facility had been resolved."""
    out: Dict[Cell, Tuple[Set[str], Set[str]]] = {}
    for item in items:
        if not item.loaded:
            continue
        technology = item.technology_after_load if after_load else 'unknown'
        for state in item.states:
            studies, owners = out.setdefault(
                (state, item.package_type, technology), (set(), set()))
            studies.add(item.study_id)
            owners.add(item.org)
    return out


def released(items: Iterable[Dataset], min_studies: int = MIN_STUDIES,
             min_owners: int = MIN_OWNERS, after_load: bool = True
             ) -> Set[str]:
    """States with at least one released cell."""
    return {cell[0] for cell, (studies, owners) in
            cells(items, after_load).items()
            if len(studies) >= min_studies and len(owners) >= min_owners}


@dataclass(frozen=True)
class MatrixObject:
    """One object of the access matrix and the resource the channels use."""
    name: str
    kind: str  # dataset | project | paper
    tier: str
    org: str
    resource: str
    grants: Tuple[str, ...] = field(default=())
    expired_grants: Tuple[str, ...] = field(default=())
    #: People listed in project_members of the dataset's research project
    #: (architecture.md 7.3: they download its non-public files).
    project_members: Tuple[str, ...] = field(default=())
    #: Under embargo (architecture.md 6.7). No matrix object is (the one
    #: seeded embargo, EMBARGOED_DATASET, is outside the matrix).
    embargoed: bool = False


def matrix_objects() -> Tuple[MatrixObject, ...]:
    """Datasets of every tier, the projects of both project tiers (never
    Private) and the paper (Public by definition) owned by alpha-energy,
    with who holds which grant."""
    def grants_on(name: str, expired: bool) -> Tuple[str, ...]:
        return tuple(g.user for g in GRANTS
                     if g.package == name and g.expired is expired)

    def project_members(name: str) -> Tuple[str, ...]:
        dataset = next(d for d in SHOWCASE_DATASETS if d.name == name)
        project = next((p for p in SHOWCASE_PROJECTS + EXAMPLE_PROJECTS
                        if p.name == dataset.project), None)
        return tuple(user for user, _role in project.members) \
            if project is not None else ()

    out: List[MatrixObject] = []
    for tier in TIERS:
        name = MATRIX_DATASETS[tier]
        out.append(MatrixObject(name, 'dataset', tier, ALPHA, 'deployments',
                                grants_on(name, False),
                                grants_on(name, True),
                                project_members(name)))
    for tier in PROJECT_TIERS:
        project = next(p for p in SHOWCASE_PROJECTS
                       if p.name == MATRIX_PROJECTS[tier])
        out.append(MatrixObject(project.name, 'project', tier, project.org,
                                project.resources[0].name,
                                grants_on(project.name, False),
                                grants_on(project.name, True)))
    paper = next(p for p in PAPERS if p.name == PAPER_OPEN_ACCESS)
    out.append(MatrixObject(paper.name, 'paper', PUBLIC, paper.org,
                            paper.resources[0].name))
    return tuple(out)


#: The users of the matrix, in the order the expected table lists them.
MATRIX_USERS = ('anonymous', OUTSIDER, MANAGER_BETA, ADMIN_BETA,
                VIEWER_ALPHA, MANAGER_ALPHA, ADMIN_ALPHA, SYSADMIN)
