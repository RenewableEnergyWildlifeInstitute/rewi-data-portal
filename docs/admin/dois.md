# Minting DOIs (sysadmins)

The portal registers DOIs for its datasets and papers with DataCite. Only
sysadmins mint, publish and withdraw them. Users and organizations learn
what a DOI means for them in [DOIs for datasets and papers](../user/dois.md).
The maintainer sets minting up (see
[Configuration reference](../maintainer/config-reference.md#doi-minting)).

## The DOI page

On a dataset or paper page, select **Manage DOI** under **At a glance**.
The page shows the record's DOI and its state. If it has no DOI, the page
shows why the record cannot get one, or the metadata DataCite would
receive.

```mermaid
stateDiagram-v2
  [*] --> Draft: Reserve
  Draft --> [*]: Delete draft
  Draft --> Findable: Publish
  [*] --> Findable: Publish
  Findable --> Registered: Withdraw
  note right of Findable: permanent, resolves to the record
  note right of Registered: resolves to a tombstone
```

- **Reserve a draft DOI** creates the DOI without publishing it. Authors
  can put it in a manuscript. A draft does not resolve, and
  **Delete draft DOI** removes it.
- **Publish DOI (permanent)** makes the DOI resolve. A published DOI can
  never be deleted.
- **Withdraw DOI** is for a record that must be made private or removed.
  Give a reason, which is shown publicly. The DOI keeps resolving, to a
  tombstone page with the citation details and the reason.

Check **What DataCite receives** before publishing. The metadata comes from
the record as a signed-out visitor sees it. It includes the title, the
authors, the description, the taxa and tags, the dates, the state names,
the licence, the project and its funding organizations. It never includes
email addresses, file links or exact locations.

## After publishing

- Edits to the record are sent to DataCite by a background job. Failed
  sends are retried every night by `ckan rewi-doi sync`. The DOI page shows
  when the record was last sent.
- Organization members cannot make the dataset PRIVATE or delete it.
  Withdraw the DOI first. Then you, or they, can make the change.
- `ckan rewi-doi status` lists every DOI. It flags a published DOI whose
  record was deleted or made private, which should be withdrawn.

Every reservation, publication, withdrawal and draft deletion is recorded on
the record's **Governance** tab.
