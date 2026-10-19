# Backups and restore

Targets: **RPO 24 hours, RTO 4 hours** (architecture.md 12.2).

```mermaid
--8<-- "docs/diagrams/backup-flow.mmd"
```

## What is backed up

Every night at 02:00 UTC, `rewi-backup.timer` runs the transient `backup`
container (`deploy/backup/backup.sh`). It:

1. streams `pg_dump -Fc --create` of each database (`ckan`, `datastore`,
   `rewi_evidence`) straight into restic. No local disk is needed, and a
   failed dump fails the snapshot instead of storing a truncated file;
2. saves `pg_dumpall --globals-only` (roles), so a restore into an empty
   cluster gets its owners and grants back;
3. saves the `ckan_storage` volume (the filestore and the Warehouse input
   archive), the `models` volume and `deploy/.env`;
4. writes a manifest of row and file counts, which the restore drill uses
   to prove a restore is complete;
5. applies retention: **30 daily, 12 weekly, 12 monthly**, and prunes once a
   week (`RESTIC_PRUNE_WEEKDAY`).

**Solr is not backed up.** It is rebuilt from the database with `ckan
search-index rebuild`. The restore script does this for you.

All snapshots of one night share a run tag (`run-YYYYMMDDTHHMMSSZ`).

## Setting up

1. Create a bucket on S3-compatible object storage with **object lock**.
   Set its default retention **shorter than 30 days** (14 days in
   governance mode is recommended), so `restic forget --prune` can delete
   expired snapshots.
2. In `deploy/.env`, set `RESTIC_REPOSITORY` (for example
   `s3:s3.us-east-1.amazonaws.com/rewi-portal-backup`), `RESTIC_PASSWORD`,
   `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` and
   `HC_URL_BACKUP`.
3. Run `make backup-init` once, then `make backup` to take the first
   backup by hand.
4. Store `RESTIC_PASSWORD` in REWI's password manager. **Without it, no
   backup can be read.**

## Day to day

```sh
make backup                 # back up now
make backups                # list complete backup runs
deploy/bin/compose.sh --profile batch run --rm backup /usr/local/bin/backup.sh check
                            # verify the repository and 5% of the data
```

## Restoring

!!! danger "Destructive"
    `make restore` **replaces** all three databases and the `ckan_storage`
    and `models` volumes of the running project.

```sh
make backups                       # pick a run
make restore RUN=run-20261014T020000Z   # or RUN=latest (the default)
```

`deploy/bin/restore.sh` asks for confirmation, then:

1. stops everything that writes, and starts only `db`;
2. restores the databases, globals and volumes (container `restore`);
3. starts the stack. The `ckan` service runs its migrations: a no-op for a
   same-version backup, an upgrade for an older one;
4. rebuilds the Solr index;
5. runs the smoke checks.

### Restoring onto a new server

1. Install the host and clone the repository ([Installation](install.md)).
2. Get the old `deploy/.env` back first. The restored roles carry the old
   **password hashes**, so the new server must use the same database
   passwords. The file is in every backup at `/data/env/.env`. With the
   repository settings and `RESTIC_PASSWORD` from the password manager, on
   any machine with restic:

    ```sh
    export RESTIC_REPOSITORY=... RESTIC_PASSWORD=... AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...
    restic snapshots --tag files            # newest "files" snapshot of the run
    restic dump <snapshot-id> /data/env/.env > deploy/.env && chmod 600 deploy/.env
    ```

3. Run `make up` (it creates empty volumes), then `make restore`.
4. Caddy re-issues the TLS certificate by itself once DNS points at the new
   host.

### Restoring part of the Warehouse

The Warehouse can always be rebuilt from CKAN and the input archive,
without a restore: see
[Evidence Warehouse → Rebuild](warehouse.md#rebuilding).

## The restore drill

On staging, `rewi-restore-test.timer` runs `deploy/bin/restore-test.sh`
every quarter. It restores the newest backup into a **throwaway** compose
project (`rewi-restoretest-<timestamp>`, with its own volumes and no proxy)
and checks that:

- CKAN starts on the restored databases and answers `status_show`;
- the database row counts and the number of files equal the backup's
  manifest;
- the rebuilt Solr index holds every non-deleted dataset;
- PostGIS answers in `rewi_evidence`.

The throwaway project is always removed afterwards. Success pings
`HC_URL_RESTORE_TEST`. Run it by hand with `make restore-test`.

Record each drill in the [verification log](verification-log.md).
