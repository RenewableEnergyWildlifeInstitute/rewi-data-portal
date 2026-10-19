# Access tiers

Every dataset has one access tier, set by its owner in the **Access tier**
field (`rewi_access_tier`). The tier decides who can find the dataset and
who can download its files (R1, R2, R20, R21).

| | PUBLIC | META-ONLY | PRIVATE |
|---|---|---|---|
| Title, description, extent, project, papers | Everyone | Everyone | Owning organization and sysadmins |
| Files, previews, API rows | Every logged-in user | Owning organization, plus users with an active grant | Owning organization |
| Licence | **CC BY 4.0** (required) | "Restricted – access by owner grant" by default | Owner's choice |
| Counts in public statistics | Yes | Dataset counts only, no measures | No |
| Counts in logged-in dashboards and the simulation model | Yes | Only if the owner allows aggregate use | Only if the owner allows aggregate use |
| Exact location allowed | Yes | No (county or state) | No (county or state) |

New datasets default to **META-ONLY**. It is the cautious choice: people can
discover the data, but the files stay with you until you decide.

!!! info "Why "CC-A" is CC BY 4.0"
    The requirements describe PUBLIC data as "CC-A". The portal reads this
    as Creative Commons Attribution 4.0 (`cc-by`) until the client confirms.
    The licence a PUBLIC dataset must use is the setting
    `rewi.access.public_license_id`. Harvested records keep their source's
    licence.

## Choosing a tier

```mermaid
--8<-- "docs/diagrams/tier-decision.mmd"
```

### Aggregate use

**Allow aggregate use** (`rewi_allow_aggregate_use`) lets a META-ONLY or
PRIVATE dataset contribute to the logged-in dashboards
(`/insights/explore`) and to training the
[simulation model](simulation.md). Rows are never shown. They only feed
counts, effort totals and model fits, and only where a number combines at
least **5 studies from 3 owners**. It is off unless you turn it on, and it
is always on for PUBLIC data.

Turning it on makes the dashboards and the simulator more useful for
everyone, because otherwise they can only use PUBLIC data.

### Location precision

**Location precision** (`rewi_location_precision`) controls how precisely
the dataset's spatial extent is published:

- **county** (default): the envelope of the counties the data touches;
- **state**: the envelope of the states;
- **exact**: the geometry as entered. This is allowed only for PUBLIC data.

Members of the owning organization always see the exact geometry. Search,
the coverage map and the DCAT feed only ever see the generalised one.
Facilities registered from META-ONLY or PRIVATE data are marked
confidential, and public maps show only their county centroid.

## Changing a tier

The owning organization's Data Managers and Administrators can change the
tier on the dataset's edit form at any time. The change takes effect
immediately: a dataset moved to PRIVATE disappears from search, and its
history becomes members-only. Every change is recorded in the dataset's
**Governance** tab (R12). See
[Tiers and aggregate use](../admin/tiers-and-aggregate-use.md) for the
details administrators need.

The portal's short "Data sharing tiers" page (`/pages/tiers`, linked in the
footer) summarises these terms for visitors.
