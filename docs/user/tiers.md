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
| Licence | CC BY 4.0 (the default) or CC0 | "Restricted – access by owner grant" by default | The owner's choice |
| Counted in the public statistics | Yes | Dataset counts only | No |
| Counted in the logged-in dashboards and the simulation model | Yes | Only with aggregate use | Only with aggregate use |
| Exact location published | Allowed, except for sensitive taxa | No, county or state only | No, county or state only |

Sysadmins can see and download every dataset. CC BY 4.0 is the Creative
Commons Attribution 4.0 licence: anyone may reuse the data if they credit
the owner. CC0 is the Creative Commons public domain dedication: anyone may
reuse the data without conditions. The client confirmed both on
2026-12-08. A harvested record keeps the licence of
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

The option **Location detail shown to others**, in the **Where were the
data collected?** section of the dataset form, sets how precisely people
outside your organization see the dataset's study area:

| Choice | What others see |
|---|---|
| **County (recommended)** | One box per state around the counties the study area lies in, never smaller than 2,500 km². This is the default. |
| **State** | One box per state the study area lies in. |
| **Exact shape (public datasets only)** | The study area itself. Only a PUBLIC dataset can use this choice, and not when its taxa include one on REWI's list of sensitive taxa (see [Sensitive taxa](uploading.md#sensitive-taxa)). |

Members of the owning organization, sysadmins and people holding an
access grant on a Restricted Access dataset see the exact study area: a
grant already gives them the data, and so its locations. Search, the
Coverage page under Insights, project maps and the DCAT catalog feed use
only the generalised one. A project's own study area is always shown at
county or state level. Public maps show a facility registered from
Restricted Access or PRIVATE data only at the centre of its county. See
[Study area](uploading.md#study-area) for adding one.

## Changing a tier

Data Managers and Administrators of the owning organization can change the
tier on the dataset's edit form at any time. The change takes effect at
once. For example, a dataset moved to PRIVATE disappears from search. The
dataset's **Governance** tab records every change.
[Tiers and aggregate use](../admin/tiers-and-aggregate-use.md) gives the
details that Data Managers and Administrators need.
