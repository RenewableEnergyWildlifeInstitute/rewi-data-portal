# Warehouse access for outside analysts

Researchers outside REWI can ask for read access to the Evidence Warehouse
(their side: [Access to the Evidence Warehouse](../user/warehouse-access.md)).
**REWI sysadmins** decide. Organizations are not asked, because contributing
data to the Warehouse is their consent, but they are told and see every
grant that covers their data on their
[organization dashboard](org-dashboard.md).

## The review queue (sysadmins)

**Sysadmin settings → Warehouse access** (`/ckan-admin/warehouse-access`)
lists pending requests: the requester's name, account, institution,
position, purpose, the data wanted, the end date wanted, the version of the
[terms](../access-terms/warehouse.md) they accepted, and their SSH public
key if they gave one (only sysadmins see it). Each new request is also
emailed to the sysadmins.

**Approve…** opens the grant's settings:

- **Access until**: the requested date or earlier, never later. Grants
  last at most 12 months (`rewi.warehouse_access.max_days`); renewal is a
  new request.
- **Database login name**: `wha_` and the user name, lower-case. Change it
  if it is taken (a staff login made with `add-analyst.sh`, or an earlier
  grant).
- **Downloads only**: no database login and no tunnel; the analyst only
  prepares downloads.
- **Scope**: data types, organizations, states, species (one per line) and
  years. An empty field means "all". The analyst sees only datasets that are
  contributed, not under embargo, currently loaded and in the scope.
  Species are matched against each dataset's species list, so a matching
  dataset is visible whole. Years are matched on the dataset's time range;
  datasets with no time range are left out when years are set.
- **Note**: emailed to the analyst.

**Deny…** needs a reason; it is emailed to the requester.

A request nobody decides within 60 days expires.

## After approval

1. The analyst gets a one-time link to set the database password (7 days).
   The evidence worker then creates the login. The grant's **Login**
   column shows `awaiting_password`, `queued`, `active`, `failed` (with the
   error; it is retried nightly), `dropping` or `dropped`.
2. The Administrators of every organization with data in the scope get one
   email: analyst, institution, purpose, scope and end date. An organization
   whose data first load into the scope later is told then, once.
3. For a database login, set up the SSH tunnel account (maintainers, see
   [Evidence Warehouse](../maintainer/warehouse.md#outside-analysts)), with
   the public key from the request.

## Revoking

**Revoke…** on a grant ends it at once: the login is removed (open sessions
end), the analyst's prepared download is deleted, the analyst is emailed
(with the reason, if you give one), and the sysadmins are asked to remove
the tunnel account. Expiry does the same, at the nightly
`analyst-logins sync`; PostgreSQL itself refuses the login after its end
date. Analysts are reminded 14 days before the end.

## Audit

Every step is in the audit log (`rewi_audit`), with titles such as
"Warehouse access requested", "Warehouse login created",
"Organization told of Warehouse access" (with the organization),
"Warehouse download fetched", "Warehouse access revoked".
