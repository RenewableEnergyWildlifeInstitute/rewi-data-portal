# Upgrades

## How versions are pinned

| What | Pinned in | Bumped by |
|---|---|---|
| Docker images (`caddy`, `postgis`, `ckan-solr`, `redis`, `ckan-base`, `rocker/r-ver`, `postgres`) | `deploy/compose.yaml`, Dockerfiles; digests by Renovate | Renovate pull requests |
| CKAN extensions (scheming, validation fork, dcat, harvest, xloader, spatial, pages) | `ckan/requirements-ext.txt` (versions or git SHAs) | Renovate pull requests |
| supercronic, restic | `ckan/Dockerfile`, `deploy/backup/Dockerfile` (sha256) | By hand |
| R packages | `renv.lock` per image | `renv::snapshot()` |
| Docs toolchain | `docs/tools/requirements.txt` | Renovate pull requests |

Every Renovate pull request runs the full CI: Python tests, R tests, the
docs build and the image builds. The nightly end-to-end suite runs too.

## Monthly: CKAN 2.11.x patches and image updates

1. Merge the Renovate pull requests that passed CI.
2. **Staging first:**

    ```sh
    git pull
    make upgrade REWI_ENV=staging
    make seed REWI_ENV=staging      # if staging was reset
    make e2e
    ```

3. **Production**, in a quiet hour:

    ```sh
    git pull
    make upgrade
    ```

`make upgrade`:

1. takes a backup (skip with `SKIP_BACKUP=1`);
2. rebuilds every image against fresh base images;
3. restarts the stack. The `ckan` service runs `ckan db upgrade`, `ckan db
   upgrade -p rewi_schemas`, `ckan db upgrade -p rewi_access` and `ckan
   rewi-warehouse upgrade`, then rebuilds stale marts;
4. re-applies the DataStore permissions and runs the smoke checks.

### Rolling back

Images are tagged with the commit they were built from. If the old images
are still on the host:

```sh
REWI_IMAGE_TAG=<previous sha> make up
```

If a migration ran that the old code cannot read, restore the backup that
`make upgrade` took: `make restore RUN=<run before the upgrade>`.

### Extension pins to re-check on every bump

- **ckanext-validation** is the qld-gov-au fork, pinned by SHA
  (`ea14c1cbab50`). It reads only `run_on_create_async` and
  `run_on_update_async`. Do not add `run_on_*_sync` keys.
- **ckanext-dcat**: `rewi_dcat` wraps `ckanext.dcat.logic._pagination_info`
  (in `dcat/paging.py`) because 2.4.4 puts `q` and `fq` into catalog paging
  URIs unencoded. Re-check the wrapper on every ckanext-dcat bump, and
  re-run `ckan rewi-dcat crosswalk-doc docs/developer/dcat-crosswalk.md`.
- **xloader**: the unvalidated-data guard relies on
  `IXloader.can_upload`.

## The CKAN 2.12 checklist (deferred)

Move to 2.12 only when **both** are true:

- [ ] upstream ckanext-validation has merged PR #121 (or the qld fork
      supports 2.12), and
- [ ] the stack passes on Python 3.14: frictionless ≥ 5.19, and check
      `tableschema`.

Then, on a branch, with CI's 2.12 matrix job green:

1. [ ] Bump `ckan/ckan-base` to 2.12 and rebuild.
2. [ ] Run `ckan db upgrade`, then `ckan datastore set-permissions`
       (`deploy/bin/datastore-permissions.sh` applies it as superuser).
3. [ ] CSRF: 2.12 removes `ckan.csrf_protection.ignore_extensions`. Delete
       the key from `20-access.ini`. Every REWI form already posts
       `h.csrf_input()`.
4. [ ] Search templates: move the theme's search overrides into
       `package/snippets/search_results.html`.
5. [ ] Workers: pass `--no-scheduler` to every worker except one, and
       consider moving the `ckan-cron` jobs to the 2.12 scheduler
       *(verify)*.
6. [ ] Activity purge: add a `@toolkit.chained_auth_function` on
       `activity_delete` in `ext/access/auth.py` that denies unless
       `rewi.governance.allow_activity_purge` is true and the user is a
       sysadmin. Restrict `ckan clean activities` the same way.
7. [ ] Optional: 2.12 file storages with S3 presigned URLs *(verify)*.
       Downloads must still pass through the E2 middleware.
8. [ ] Run the end-to-end tier matrix (`make e2e`) on staging before
       release.

Record the outcome in the [verification log](verification-log.md).
