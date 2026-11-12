# Access tiers

Every dataset has one of three access tiers: PUBLIC, Restricted Access or PRIVATE.
The tier decides who can find the dataset and who can download its files.
This page describes the tiers, the two options that go with them, and what
happens when a tier changes.

## The three tiers

The owning organization sets the tier in the **Access** field of the
dataset form. A new dataset is Restricted Access unless you choose otherwise. This
is the cautious choice: people can find the dataset, but the files stay
with your organization until you decide to share them.

A dataset's *description* is everything except its files: its title,
summary, study area, dates, project and papers. The tiers differ as
follows:

| | PUBLIC | Restricted Access | PRIVATE |
|---|---|---|---|
| Who can see the description | Everyone | Everyone | The owning organization |
| Who can download files, previews and API rows | Every logged-in user | The owning organization, and users with an active grant | The owning organization |
| Licence | CC BY 4.0, required | "Restricted – access by owner grant" by default | The owner's choice |
| Counted in the public statistics | Yes | Dataset counts only | No |
| Counted in the logged-in dashboards and the simulation model | Yes | Only with aggregate use | Only with aggregate use |
| Exact location published | Allowed | No, county or state only | No, county or state only |

Sysadmins can see and download every dataset. CC BY 4.0 is the Creative
Commons Attribution 4.0 licence. A harvested record keeps the licence of
its source. The **Data sharing tiers** page, linked in the portal's
footer, summarises the tiers for visitors.

## Choosing a tier

The following diagram shows the questions that decide a dataset's tier and
its two options:

```mermaid
--8<-- "docs/diagrams/tier-decision.mmd"
```

### Aggregate use

The option **Allow these data to contribute to summary statistics and
models** lets a Restricted Access or PRIVATE dataset count towards the logged-in
dashboards and the training of the [simulation model](simulation.md). Its
rows are never shown. They count only towards totals and model fits, and
only where a number combines at least 5 studies from 3 owners. The
**Effort** section of a research project's page is the exception: it shows
the project's survey effort to logged-in users even when fewer datasets
contribute. The option is off unless you turn it on. PUBLIC data always
counts.

Without this option, the dashboards and the simulator can use only PUBLIC
data, so turning it on makes them more useful for everyone.

### Location precision

The option **Location precision shown to others** sets how precisely
people outside your organization see the dataset's study area:

| Choice | What others see |
|---|---|
| **County** | The bounding box of the counties the study area touches. This is the default. |
| **State** | The bounding box of the states the study area touches. |
| **Exact (public data only)** | The study area as entered. Only a PUBLIC dataset can use this choice. |

Members of the owning organization always see the exact study area.
Search, the coverage map and the DCAT catalog feed use only the
generalised one. Public maps show a facility registered from Restricted Access or
PRIVATE data only at the centre of its county.

## Changing a tier

Data Managers and Administrators of the owning organization can change the
tier on the dataset's edit form at any time. The change takes effect at
once. For example, a dataset moved to PRIVATE disappears from search. The
dataset's **Governance** tab records every change.
[Tiers and aggregate use](../admin/tiers-and-aggregate-use.md) gives the
details that Data Managers and Administrators need.
