# Access tiers

Every dataset has one of three access tiers: Public, Restricted Access or Private.
The tier decides who can find the dataset, who can download its files and
its licence. Whether its rows join the pooled Evidence Warehouse statistics
and models is a separate choice, except for Public data. This page
describes the tiers, the two options that go with
them, and what happens when a tier changes.

## The three tiers

The owning organization sets the tier in the **Access & license** field of
the dataset form. A new dataset is Restricted Access unless you choose otherwise. This
is the cautious choice: people can find the dataset, but the files stay
with your organization until you decide to share them.

A dataset's *description* is everything except its files: its title,
summary, study area, dates, project and papers. The tiers differ as
follows:

| | Public | Restricted Access | Private |
|---|---|---|---|
| Who can see the description | Everyone | Everyone | The owning organization |
| Who can download files, previews and API rows | Every logged-in user (under embargo: as for Restricted Access) | The owning organization, users with an active grant, and the listed members of the dataset's research project | The owning organization |
| Licence | CC BY-SA 4.0 | "Owner-managed – files shared by owner grant" | "Private – files kept within the organization (portal operators can access them)" |
| Counted in the public statistics | Yes | Dataset counts only | No |
| Counted in the logged-in dashboards and the simulation model | Always | Only if the owner contributes the dataset | Only if the owner contributes the dataset |
| Exact location published | Allowed, except for sensitive taxa | No, county or state only | No, county or state only |

Sysadmins can see and download every dataset. Each tier has exactly one
licence, and the portal sets it from the tier every time the dataset is
saved; there is no separate licence field. CC BY-SA 4.0 is the Creative
Commons Attribution-ShareAlike 4.0 licence: anyone may reuse the data if
they credit the owner and share what they build from it under the same
licence. The client chose it on 2026-12-11, replacing the earlier choice of
CC BY 4.0 or CC0. A harvested record and a paper keep the licence of their
source. The [Access terms](../access-terms/index.md), linked in the
portal's footer and from the **Request access** form, state the tiers as
terms for visitors.

## Choosing a tier

The following diagram shows the questions that decide a dataset's tier and
its two options:

```mermaid
--8<-- "docs/diagrams/tier-decision.mmd"
```

### Contributing to the Evidence Warehouse

The option **Contribute to the Evidence Warehouse** lets REWI load a
dataset's data into its Evidence Warehouse and use them in the logged-in
dashboards, the training of the [simulation model](simulation.md), and
the Warehouse access it gives approved outside researchers
([Warehouse access](warehouse-access.md)). It is a separate choice from
the tier, and the form shows it for every tier:

- Public datasets are always contributed: the box is ticked and cannot be
  cleared. Facility registers are always contributed too.
- Restricted Access and Private datasets are contributed only if you tick
  the box. It is off unless you turn it on, and you can change your mind
  at any time. When you turn it on, you also confirm "I confirm that I
  have the appropriate permissions and data sharing agreements to
  contribute this data."; the form is not saved without it. A Private
  dataset that is contributed stays hidden from other users.
- When you change a Public dataset to another tier, the box is cleared, so
  you choose again.
- Contributing does not change who can download the files: the tier
  decides that.

The rows are never shown. They count only towards totals and model fits,
and only where a number combines at least 5 studies from 3 owners. The
**Effort** section of a research project's page is the exception: it shows
the project's survey effort to logged-in users even when fewer datasets
contribute.

Without contributions, the dashboards and the simulator can use only
Public data, so contributing makes them more useful for everyone. The rules
are described for Administrators and Data Managers in
[Tiers, contribution and embargo](../admin/tiers-and-aggregate-use.md).

### Location precision

The option **Location detail shown to others**, in the **Where were the
data collected?** section of the dataset form, sets how precisely people
outside your organization see the dataset's study area:

| Choice | What others see |
|---|---|
| **County (recommended)** | One box per state around the counties the study area lies in, never smaller than 2,500 km². This is the default. |
| **State** | One box per state the study area lies in. |
| **Exact shape (public datasets only)** | The study area itself. Only a Public dataset can use this choice, and not when its taxa include one on REWI's list of sensitive taxa (see [Sensitive taxa](uploading.md#sensitive-taxa)). |

Members of the owning organization, sysadmins, people holding an
access grant on a Restricted Access dataset and the listed members of its
research project see the exact study area: they can download the data
already, and so its locations. Search, the
Coverage page under Insights, project maps and the DCAT catalog feed use
only the generalised one. A project's own study area is always shown at
county or state level. Public maps show a facility registered from
Restricted Access or Private data only at the centre of its county. See
[Study area](uploading.md#study-area) for adding one.

### Embargo

An owner can hold a dataset back until a date, for example while a paper is
under review, by setting **Embargo until** on the dataset form (a reason is optional).
The dataset is then marked "Embargoed until" the date. Until 00:00 UTC on
that date a Public dataset's files are shared as if it were Restricted
Access: the owning organization, people it grants access and the listed
members of its research project can download them, and other logged-in
users can [request access](request-access.md). The data are not loaded
into the Evidence Warehouse until the date. The description stays as
visible as the tier allows.

### Research project members

The people listed as members of a research project can download the files
of the project's Restricted Access datasets, and of its datasets under
embargo, without a request. Members of a collaborating organization get
this only if they are listed themselves. Linking a dataset to a project
therefore shares its files with the project team. Private datasets cannot
be linked to a project or listed by a paper, so they are never shared
this way.

## Changing a tier

Data Managers and Administrators of the owning organization can change the
tier on the dataset's edit form at any time. The change takes effect at
once, and the licence changes with the tier. For example, a dataset moved
to Private disappears from search; a dataset that is linked to a research
project or listed by a paper cannot be made Private until the link is
removed. A dataset moved from Public to another
tier stops counting in the pooled statistics unless you tick **Contribute
to the Evidence Warehouse** in the same save. The dataset's
**Governance** tab records every change.
[Tiers, contribution and embargo](../admin/tiers-and-aggregate-use.md) gives the
details that Data Managers and Administrators need.
