# DOIs for datasets and papers

A DOI is a permanent identifier for citing a dataset or paper, such as
`https://doi.org/10.xxxxx/abcd-1234`. It always leads to the record's page,
even if the record is renamed.

## DOIs on the portal

- A paper published in a journal keeps its **publisher's DOI**, shown in its
  **DOI** field.
- The portal can also give its own DOI to a dataset, or to a paper that has
  no DOI (a report, for example). REWI registers these with
  [DataCite](https://datacite.org).
- A record with a portal DOI shows it under **At a glance**. A dataset's
  **Cite as** line then uses the DOI instead of the page address.

## Getting a DOI

Ask a REWI sysadmin. Only sysadmins issue DOIs, because a DOI cannot be
deleted once it is published. A record can get one when:

- it is a dataset or a paper (projects do not get DOIs);
- it is PUBLIC or Restricted Access, so the DOI leads anyone to its page;
- it was uploaded to this portal, not harvested from another catalogue;
- a dataset has not failed validation;
- it does not have a DOI already.

The DOI's citation lists the paper's authors, or the dataset's
**Author** field. When that field is empty, it lists the organization.
Fill in **Author** before you ask, as `Family, Given; Family, Given`.

## After a DOI is published

- When you edit the record, its DOI information at DataCite is updated
  automatically.
- A dataset with a published DOI cannot be made PRIVATE or deleted by its
  organization. Ask a sysadmin: they *withdraw* the DOI first. A withdrawn
  DOI still works, but leads to a page with the citation details and the
  reason for the withdrawal.
