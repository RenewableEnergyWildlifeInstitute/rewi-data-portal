# Tiers and aggregate use

Data Managers and Administrators set each dataset's access tier and decide
whether it allows aggregate use. This page gives the rules for setting a
tier, what a change of tier does, and what aggregate use shares. The tiers
themselves are described in [Access tiers](../user/tiers.md).

## Tier rules

You set the tier in the **Access & license** field of the dataset form. New datasets
start as Restricted Access. This field is the only way to change who can see a
dataset. CKAN's own visibility field and its buttons for making many
datasets public or private at once are switched off. They could make the
visibility disagree with the tier.

The form applies these rules:

| Rule | Reason |
|---|---|
| PUBLIC data use **Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0)** | The client's decision of 2026-12-11, replacing CC BY 4.0 or CC0 |
| Restricted Access data use **Owner-managed – files shared by owner grant** | The licence then states the same terms as the grants |
| PRIVATE data use **Hidden – not shared outside the organization** | The data are not shared outside the organization |
| PRIVATE data never count towards the pooled statistics and models | The client's decision of 2026-12-11 |
| Restricted Access and PRIVATE files must be uploaded, not linked | The portal cannot control access to a file stored elsewhere. A sysadmin can make an exception. |
| **Location detail shown to others** can be **Exact shape** only for PUBLIC data | Non-members see the study area of other data only at county or state level; people with an active access grant see the exact shape |
| **Exact shape** is refused when the dataset's taxa include one on REWI's list of sensitive taxa | Exact locations of sensitive species must not be published. Data filled in by the portal or harvested are shown at county level instead, with a note to the owner. |

Each tier has exactly one licence. The form has no separate licence field:
the portal sets the licence from the tier every time the dataset is saved.
A PUBLIC save through the API that names another licence, such as CC BY 4.0,
is refused.
Restricted Access and PRIVATE saves get their tier's licence whatever was
sent. Papers and harvested records keep the licence of their source.

## Changing the tier

A change of tier takes effect when you save the dataset form:

| Change | What happens |
|---|---|
| Restricted Access → PUBLIC | Every logged-in user can download the files, so existing grants no longer matter. The licence becomes CC BY-SA 4.0, and the dataset's measures start to count in public statistics and in the pooled statistics and models. |
| PUBLIC → Restricted Access | Downloads now need membership or a grant. The licence becomes the owner-managed one. People who downloaded the files before keep their copies, under the licence they had. The form then shows the aggregate-use checkbox, so review it before you save. |
| Any tier → PRIVATE | Non-members can no longer find the dataset in search, on the coverage map or in the DCAT feed. Its earlier activity history becomes visible to members only. Grants stop working, and nobody can send a new request. The licence becomes the hidden one, and the dataset stops counting in the pooled statistics and models. |
| PRIVATE → Restricted Access or PUBLIC | Everyone can see the metadata, so check the description and the study area before you save. The licence changes with the tier. If the dataset becomes Restricted Access, grants that have not ended work again. |

The audit log and the dataset's **Governance** tab record each change, with
the old and the new tier. The Warehouse and the public statistics follow
the change straight away.

## Aggregate use

Whether a dataset's rows feed the portal's pooled summaries and the
simulation model follows its tier:

| Tier | Aggregate use |
|---|---|
| PUBLIC | Always on |
| Restricted Access | Off until you tick **Add these data to the pooled Evidence Warehouse statistics and models**. The form shows this checkbox only while Restricted Access is selected. |
| PRIVATE | Always off. To pool hidden data, choose Restricted Access and opt in. |

The client decided this on 2026-12-11, replacing the opt-in for both
Restricted Access and PRIVATE data of 2026-12-08 (see
[Client decisions](../index.md#client-decisions)).

When aggregate use is on, the dataset's rows contribute to:

- the state and species summaries that logged-in users see on
  `/insights/explore`
- the **Effort** section of its research project's page, as logged-in users
  see it
- the training data of the solar camera-trap simulation model

When it is off, none of the dataset's measures are used anywhere. A
Restricted Access dataset still counts as one dataset in the public counts of
datasets.

The portal protects contributors in these ways:

- No row is ever shown, and apps cannot read rows.
- The state and species summaries show a number only when it combines at
  least 5 studies from 3 owning organizations. They never show a total from
  which someone could work out a hidden number by subtraction.
- The simulator shows a species only when it has the same support.

The **Effort** section of a project page is not covered by this rule. It
adds up the project's contributing datasets, so if yours is the only one,
logged-in users see its own totals, such as camera-days and detections.

Opting in makes the summaries and the simulator more useful. With PUBLIC
data alone, many states and species stay hidden, and the simulator has
little to learn from. The aggregate-use notice on the
[organization dashboard](org-dashboard.md) lists the Restricted Access datasets that have not
opted in.
