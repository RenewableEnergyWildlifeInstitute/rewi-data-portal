# Backups and restore

This page describes the nightly backup, restores on the same or a new
server, and the quarterly restore drill. The backups aim at a recovery
point objective of 24 hours and a recovery time objective of 4 hours: at
most one day of data is lost, and a restore takes at most four hours. The
architecture's section on
[backups](../architecture.md#122-backups) explains the design.

```mermaid
--8<-- "docs/diagrams/backup-flow.mmd"
```

## What is backed up

Every night at 02:00 UTC, `rewi-backup.timer` runs the transient `backup`
container, which runs `deploy/backup/backup.sh`. The script does the
following:

1. It streams `pg_dump -Fc --create` of each database, `ckan`,
   `datastore` and `rewi_evidence`, straight into restic. No local disk
   is needed, and a failed dump fails the snapshot instead of storing a
   truncated file.
2. It saves `pg_dumpall --globals-only`, so that a restore into an empty
   cluster gets its roles, owners and grants back.
3. It saves the `ckan_storage` volume, with the filestore and the
   Warehouse input archive, the `models` volume and `deploy/.env`.
4. It writes a manifest of row and file counts, which the restore drill
   uses to prove that a restore is complete.
5. It keeps 30 daily, 12 weekly and 12 monthly snapshots, and prunes the
   repository once a week, on the day `RESTIC_PRUNE_WEEKDAY` sets.

All snapshots of one night share a run tag, `run-YYYYMMDDTHHMMSSZ`.

Solr is not backed up: the restore script rebuilds it from the database
with `ckan search-index rebuild`. Neither are the `r_cache` volume and any
volume added later.

## Setting up backups

The backups go to a restic repository on S3-compatible object storage.
Set it up once per server:

1. Create a bucket with object lock. Set its default retention shorter
   than 30 days, so that `restic forget --prune` can delete expired
   snapshots. 14 days in governance mode is recommended.
2. In `deploy/.env`, set `RESTIC_REPOSITORY`, `RESTIC_PASSWORD`,
   `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` and
   `HC_URL_BACKUP`. On AWS, the repository looks like
   `s3:s3.us-east-1.amazonaws.com/rewi-portal-backup`.
3. Create the repository, then take the first backup:

    ```sh
    make backup-init
    make backup
    ```

4. Store `RESTIC_PASSWORD` in REWI's password manager. Without it, no
   backup can be read.

## Taking and checking backups

These commands can run at any time:

```sh
make backup                 # back up now
make backups                # list the complete backup runs
deploy/bin/compose.sh --profile batch run --rm backup /usr/local/bin/backup.sh check
                            # verify the repository and 5% of the data
```

## Restoring

`make restore` restores one backup run, by default `latest`, into the
running project.

!!! danger
    `make restore` replaces all three databases and the `ckan_storage` and
    `models` volumes of the running project. Everything written since that
    backup is lost.

To restore a backup:

1. List the runs, and pick one:

    ```sh
    make backups
    ```

2. Restore it:

    ```sh
    make restore RUN=run-20261014T020000Z
    ```

    To continue, type the compose project name, `rewi`, when the script
    asks for it.

`deploy/bin/restore.sh` then stops every service that writes, starts only
`db`, and restores the databases, roles and volumes in the `restore`
container. It starts `ckan`, whose migrations upgrade an older backup,
rebuilds the Solr index, starts the rest of the stack and runs the smoke
checks.

The Warehouse can be rebuilt from CKAN and the input archive without a
restore. See [Rebuilding the Warehouse](warehouse.md#rebuilding-the-warehouse).

### Restoring onto a new server

The restored roles carry the old password hashes, so the new server must
use the same database passwords. Get the old `deploy/.env` back before you
start the stack:

1. Prepare the host and clone the repository, as in
   [Installation](install.md).
2. Restore `deploy/.env` from the backup, which holds it at
   `/data/env/.env`. On any machine with restic, use the repository
   settings and `RESTIC_PASSWORD` from the password manager:

    ```sh
    export RESTIC_REPOSITORY=... RESTIC_PASSWORD=... AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...
    restic snapshots --tag files            # newest "files" snapshot of the run
    restic dump <snapshot-id> /data/env/.env > deploy/.env && chmod 600 deploy/.env
    ```

3. Start the stack, which creates empty volumes, then restore:

    ```sh
    make up
    make restore
    ```

When DNS points at the new host, Caddy issues a new TLS certificate by
itself.

## The restore drill

On staging, `rewi-restore-test.timer` runs `deploy/bin/restore-test.sh`
every quarter. The script restores the newest backup into a throwaway
compose project, `rewi-restoretest-<timestamp>`, with its own volumes and
no proxy. It then checks these points:

- CKAN starts on the restored databases and answers `status_show`.
- The row counts of the databases and the number of files equal the
  backup's manifest.
- The rebuilt Solr index holds every dataset that is not deleted.
- PostGIS answers in `rewi_evidence`.

The script always removes the throwaway project, and pings
`HC_URL_RESTORE_TEST` on success. To run the drill by hand:

```sh
make restore-test
```

Record each drill in the [verification log](verification-log.md).
