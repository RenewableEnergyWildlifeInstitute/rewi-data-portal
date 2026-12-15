# Dashboards and maps

The portal summarises where wildlife data exists and what it holds,
without showing anyone's rows. This page describes the statistics pages
and maps, who can see them, and when their numbers change.

| Page | Address | Who can see it |
|---|---|---|
| Home-page statistics | `/` | Everyone |
| Portal statistics | `/insights` | Everyone |
| US data coverage | `/insights/coverage` | Everyone |
| Explore by state and species | `/insights/explore` | Logged-in users |
| Apps and insights | `/apps` | Everyone, but each app sets who can open it |
| Organization dashboard | `/organization/<name>/dashboard` | Members of the organization, as described in [Organization dashboard](../admin/org-dashboard.md) |

All of these pages except the organization dashboard are in the
**Explore** menu.

## Portal statistics

The **Portal statistics** page and the home page count datasets by access
tier, package type and validation status. They also count organizations,
research projects, papers, states covered, species detected, camera-trap
days and GPS fixes.

Dataset counts include Public and Restricted Access datasets, because their
descriptions are public. Measures taken from the data itself, such as
species, camera-trap days and GPS fixes, come from Public data only.

## US data coverage

The **US data coverage** map shades each state by the measure you choose
in **Show**: datasets, research projects, organizations, facilities,
camera deployments, camera-trap days or species detected. You can filter
it by **Package type**, **Technology** and **Year**. The measures count
the same data as the portal statistics.

**Show 50 km hexagons with data** marks where data exists, as presence
only, never counts. The map uses the same generalised locations as search,
so it never shows an exact site. Scripts can read the same data through
the API action `rewi_stats_coverage`.

![The US data coverage map, shaded by datasets per state, with the 50 km hexagon layer](../assets/screenshots/coverage.png){ .screenshot }

## Explore by state and species

The **Explore by state and species** page is for logged-in users. A map
and a table show the studies, owners, datasets, deployments and
camera-trap days of each state. The **Species by region** table shows
species detections per state or per Bird Conservation Region. These
numbers come from the data
[contributed to the Evidence Warehouse](tiers.md#contributing-to-the-evidence-warehouse):
all Public data and the Restricted Access and Private data whose owners
contribute them, except data under embargo.

### The 5 studies from 3 owners rule

To protect contributors, a number is shown only when it comes from at
least 5 studies owned by at least 3 organizations. A *study* is a research
project, or a dataset that belongs to no project. States below the
threshold are hatched on the map and marked **Fewer than 5 studies from 3
owners**.

Totals add up only the numbers that are shown. The portal never shows a
total beside a hidden number, because the hidden number could then be
worked out by subtraction.

![The Explore by state and species page, with the map (1) and the states table (2); hatched states are below the threshold](../assets/screenshots/explore.png){ .screenshot }

## Updates

The dashboards read summary tables that the portal rebuilds after every
Warehouse load and every night at 03:00 UTC. A page can show results up
to 10 minutes older than the tables. The statistics and coverage pages
give the time of their data after **Data as of**. On a new portal, the
pages say that they are being prepared until the first nightly update.
