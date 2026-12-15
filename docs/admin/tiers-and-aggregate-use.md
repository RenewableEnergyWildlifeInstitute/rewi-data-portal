# Tiers, contribution and embargo

Data Managers and Administrators make three choices for each dataset: its
access tier, whether it is contributed to REWI's Evidence Warehouse, and
whether it is under embargo. This page gives the rules for each and what a
change does. The tiers themselves are described in
[Access tiers](../user/tiers.md).

## Tier rules

You set the tier in the **Access & license** field of the dataset form. New datasets
start as Restricted Access. This field is the only way to change who can see a
dataset. CKAN's own visibility field and its buttons for making many
datasets public or private at once are switched off. They could make the
visibility disagree with the tier.

The form applies these rules:

| Rule | Reason |
|---|---|
| Public data use **Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0)** | The client's decision of 2026-12-11, replacing CC BY 4.0 or CC0 |
| Restricted Access data use **Owner-managed – files shared by owner grant** | The licence then states the same terms as the grants |
| Private data use **Private – files kept within the organization (portal operators can access them)** | The files are not shared with other users. REWI's sysadmins, who run the portal, can reach every file, so "hidden" is a promise in the [access terms](../access-terms/index.md), not a lock against REWI. |
| A dataset in a research project, or listed by a paper, must be Public or Restricted Access | A project's and a paper's datasets must at least be findable. The form refuses a Private dataset with a project, and refuses to make a project's dataset Private: choose another tier or remove it from the project first. A paper cannot list a Private dataset, and a dataset that papers list cannot be made Private until their editors remove it. |
| Restricted Access and Private files must be uploaded, not linked | The portal cannot control access to a file stored elsewhere. A sysadmin can make an exception. |
| **Location detail shown to others** can be **Exact shape** only for Public data | Non-members see the study area of other data only at county or state level; people with an active access grant, and the listed members of the dataset's research project, see the exact shape |
| **Exact shape** is refused when the dataset's taxa include one on REWI's list of sensitive taxa | Exact locations of sensitive species must not be published. Data filled in by the portal or harvested are shown at county level instead, with a note to the owner. |

Each tier has exactly one licence. The form has no separate licence field:
the portal sets the licence from the tier every time the dataset is saved.
A Public save through the API that names another licence, such as CC BY 4.0,
is refused.
Restricted Access and Private saves get their tier's licence whatever was
sent. Papers and harvested records keep the licence of their source.

The licence covers the files. Contributing to the Evidence Warehouse is a
separate choice, described below.

Research projects themselves are Public or Restricted Access, never
Private: a project page holds no data, and both tiers show it to everyone.
Because an organization that is hidden from other users can hold only
Private records, its datasets cannot join research projects and it cannot
lead one. Its people can still be listed as members of another
organization's project.

## Changing the tier

A change of tier takes effect when you save the dataset form:

| Change | What happens |
|---|---|
| Restricted Access → Public | Every logged-in user can download the files, so existing grants no longer matter. The licence becomes CC BY-SA 4.0, and the dataset is contributed to the Evidence Warehouse, as every Public dataset is. |
| Public → Restricted Access | Downloads now need membership, a grant or a listing as a member of the dataset's research project. The licence becomes the owner-managed one. People who downloaded the files before keep their copies, under the licence they had. **Contribute to the Evidence Warehouse** is switched off unless you tick it in the same save. |
| Restricted Access or Public → Private | Refused while the dataset is in a research project or listed by a paper. Otherwise non-members can no longer find the dataset in search, on the coverage map or in the DCAT feed. Its earlier activity history becomes visible to members only. Grants stop working, and nobody can send a new request. The licence becomes the Private one. A Restricted Access dataset keeps its contribution choice; a Public one stops being contributed unless you tick **Contribute to the Evidence Warehouse** in the same save. |
| Private → Restricted Access or Public | Everyone can see the metadata, so check the description and the study area before you save. The licence changes with the tier. If the dataset becomes Restricted Access, grants that have not ended work again. |

The audit log and the dataset's **Governance** tab record each change, with
the old and the new tier. The Warehouse and the public statistics follow
the change straight away.

## Contributing to the Evidence Warehouse

The Evidence Warehouse is REWI's combined database of validated data from
every contributing organization. Ticking **Contribute to the Evidence
Warehouse** on the dataset form lets REWI:

- load the dataset's validated tables into the Warehouse and analyse them;
- include them in the pooled statistics that logged-in users see on
  `/insights/explore`, in the **Effort** section of the dataset's research
  project, and in the training data of the solar camera-trap simulation
  model;
- give outside researchers access to Warehouse data, after they apply and
  REWI approves. You are not asked about each request, because contributing
  is your consent, but your organization is notified of each approval and
  the grant appears on your [organization dashboard](org-dashboard.md).

| Tier | Contribution |
|---|---|
| Public | Always contributed |
| Restricted Access | Off until you tick the box. You still decide who outside REWI can download the files. |
| Private | Off until you tick the box. The dataset stays hidden from other users while REWI can use the data. |

When you tick the box for Restricted Access or Private data, the form also
asks you to confirm:

> I confirm that I have the appropriate permissions and data sharing
> agreements to contribute this data.

The dataset is not saved without this confirmation. It is asked only when
you turn contribution on, not when you save a dataset that already
contributes. For Public data and facility registers, which are always
contributed, the form shows the statement as text. Your confirmation is
recorded with the change on the dataset's **Governance** tab ("Contribution
changed", "consent confirmed"). API clients send
`rewi_contribution_consent: true` with `rewi_allow_aggregate_use: true`.

Only contributed datasets are loaded into the Warehouse. A dataset that is
not contributed is still validated, listed (unless it is Private) and
downloadable on its tier's terms, but REWI analysts and outside researchers
never see its data.

You can change your mind at any time. Ticking the box loads the latest
valid version; clearing it removes the dataset's data from the Warehouse
and from the pooled statistics straight away. The simulation model is
retrained weekly, so it stops using the data at its next training.

The [organization dashboard](org-dashboard.md#evidence-warehouse-contribution)
lists your valid datasets that are not contributed. Administrators and Data
Managers can contribute them from there, one at a time or up to 25 together,
after confirming the same statement in a dialog. To stop contributing, edit
the dataset and untick the box: the dashboard does not offer this, because
it removes data from the Warehouse and from pooled results.

The portal protects contributors in these ways:

- No row is ever shown on the portal, and apps cannot read rows.
- The state and species summaries show a number only when it combines at
  least 5 studies from 3 owning organizations. They never show a total from
  which someone could work out a hidden number by subtraction.
- The simulator shows a species only when it has the same support.
- Outside researchers get time-limited access, and every grant is recorded.

The **Effort** section of a project page is not covered by the 5-and-3
rule. It adds up the project's contributed datasets, so if yours is the
only one, logged-in users see its own totals, such as camera-days and
detections.

Contributing makes the summaries and the simulator more useful. With Public
data alone, many states and species stay hidden, and the simulator has
little to learn from.

## Research project members

People listed as members of a research project can download the files of
every Restricted Access dataset linked to the project, and of every
linked dataset under embargo, without asking for access. Linking a dataset
to a project is therefore a way of sharing its files with the project team;
the dataset form says so next to **Research project**.

Only the people listed on the project count. Members of a collaborating
organization get the files only if they are listed themselves. Being listed
gives no other rights: a project member cannot edit your dataset, and
Private datasets are never shared this way. A person stops being able to
download as soon as they are removed from the list, or the dataset leaves
the project.

## Embargo

An embargo holds a dataset back until a date you choose, for example until
a paper is published. Set it in the dataset form with **Embargo until**;
the date must be in the future. **Reason for the embargo** is optional: a
note for your colleagues, such as "Paper under review", shown with the date
and recorded with the change. Until that date:

- a Public dataset's files are no longer open to every logged-in user.
  Your organization's members, the people you grant access and the listed
  members of the dataset's research project can still download them;
- people outside your organization can ask for access to an embargoed
  Public dataset, as they can for a Restricted Access one. A grant you
  approve works at once, during the embargo;
- the data are not loaded into the Evidence Warehouse, even if the dataset
  is contributed. Data already loaded are taken out when you set the
  embargo.

The dataset's metadata stay as visible as its tier allows, marked
"Embargoed until" the date, and the **Access & use** card shows the date
and, when you gave one, the reason.

The embargo ends at 00:00 UTC on the date. Then both are released together:
the files become available on the tier's terms, and a contributed dataset is
loaded into the Warehouse, provided its data are valid. A nightly job
records the end on the **Governance** tab and queues the Warehouse load. Your
organization's Administrators and Data Managers get an email 14 days before
the end date. To extend, shorten or lift the embargo, edit the date at any
time; clearing it lifts the embargo straight away. The **Governance** tab
records each change with who made it, the old and new dates and the reason.
