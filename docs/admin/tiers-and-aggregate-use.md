# Tiers and aggregate use

The tier rules for everyone are in [Access tiers](../user/tiers.md). This
page covers what Data Managers and Administrators need to know when they
set or change them.

## Setting the tier

The **Access** field on the dataset form takes PUBLIC, META-ONLY (the
default) or PRIVATE. It is the only way to change visibility. CKAN's own
*Visibility* field is removed, and the bulk "make public / make private"
buttons on the organization page are switched off, because they would put
the tier and the visibility out of step.

Rules the form enforces:

| Rule | Why |
|---|---|
| PUBLIC requires the licence **CC BY 4.0** | R21: public data is shared under "CC-A", read as CC BY 4.0 (`rewi.access.public_license_id`) |
| META-ONLY defaults to the licence **Restricted – access by owner grant** | The licence says what the grant terms say |
| META-ONLY and PRIVATE files must be **uploaded**, not linked | An external URL cannot be gated. Sysadmins can make exceptions. |
| **Exact** location precision is allowed only for PUBLIC | Locations of restricted data are generalised to counties or states |

## Changing the tier

| Change | What happens at once |
|---|---|
| META-ONLY → PUBLIC | Every logged-in user can download. Existing grants no longer matter. The dataset's numbers start counting in public statistics. |
| PUBLIC → META-ONLY | Downloads now need membership or a grant. Anyone who downloaded before keeps their copy, under CC BY. |
| any → PRIVATE | The dataset disappears from search, the coverage map and DCAT for non-members. Its earlier activity history becomes members-only straight away (a nightly job double-checks). Pending requests can no longer be decided. |
| PRIVATE → META-ONLY or PUBLIC | The metadata becomes visible to everyone. Check the description and the study area first. |

Each tier change is recorded with the old and new values in the audit log
and the Governance tab (R12). The Warehouse's copy of the tier is updated in
the same request, and the summary tables are rebuilt straight afterwards,
so public statistics never use the old tier.

## Aggregate use

**Allow these data to contribute to summary statistics and models**
(`rewi_allow_aggregate_use`):

- is **always on** for PUBLIC data;
- is **off by default** for META-ONLY and PRIVATE data. Turn it on to
  contribute.

When it is on, the dataset's rows feed:

- the logged-in dashboards at `/insights/explore` (state and species
  summaries);
- project effort shown to logged-in users;
- the training data of the solar camera-trap simulation model.

When it is off, the dataset still counts as one dataset in public counts
if it is META-ONLY, but none of its measures are used anywhere.

What contributors are protected by:

- No row is ever shown. Apps cannot read rows at all.
- A number is released only when it combines **at least 5 studies from 3
  owning organizations**, and no total is shown that would let anyone
  subtract a hidden number.
- The simulator shows a species only with the same 5-from-3 support.

Opting in matters: with only PUBLIC data, many states and species stay
hidden, and the simulator has little to learn from. The organization
dashboard lists the datasets that have not opted in.

!!! note "Provisional default"
    "Opt-in" is the current default for META-ONLY and PRIVATE data. The
    client may change it (architecture.md 15, question 3).
