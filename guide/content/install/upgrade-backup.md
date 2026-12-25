# Upgrade and backup

**You need:** a shell on the host, the stack's `.env` file, and enough free disk for the backup.

## Upgrade

Upgrade Girder first, then the workers. Girder and the worker images must match. An old worker can no longer send
its results, and its jobs stay queued.

1. Back up first ([Backup](#backup)).
2. Update the repository and rebuild the web clients:

    ```bash
    git pull
    bash build-frontend.sh
    ```

3. Rebuild and restart the Girder stack you use:

    ```bash
    cd deploy/testing      # or deploy/full
    docker compose up -d --build
    ```

    If you upgrade from a version that ran the Celery worker for the tools, add `--remove-orphans` to remove the old
    containers: `docker compose up -d --build --remove-orphans`.

    The upgrade does not change the admin password. An installation created with the old default `changeme_admin` keeps
    it: change it in Girder, and set the same value in `.env`.

4. Rebuild and restart the worker images you use ([Remote workers](remote-workers.md)). The pull worker reads its
   secret from `deploy/remote-worker/.env`; the file is created only the first time, so keep it when you update.
5. In the admin page ([Workers](../admin/workers.md)), click **Test** on each worker.

!!! warning "Manifest changes need Approve"
    A new or changed manifest does nothing until an admin approves it. After an upgrade, check every worker and
    approve each manifest that is marked as changed.

## Rollback

The guide has no tested rollback procedure. To go back, restore the backup taken before the upgrade (see below), check
out the previous version of the repository, and rebuild. Test this on a copy first.

!!! warning "To verify"
    No rollback was run.

## Backup

Back up three things: the database, the assetstore and the secrets. The database and the assetstore must match each
other, so stop the Girder services while you copy them.

| What | Testing stack volume or container | Full stack volume or container |
|---|---|---|
| Database | container `diadema-test-mongodb` | container `diadema-full-mongodb` |
| Assetstore (uploads and results) | volume `diadema-test-girder-assetstore` | volume `diadema-full-girder-assetstore` |
| Internal CA (full stack) | none | volume `diadema-full-certs` |
| Secrets | `deploy/testing/.env` | `deploy/full/.env` |

!!! warning "Procedure to try, not run"
    This procedure was written from the compose files and has **not** been run. Run it on a test host first, and check
    the archive before you rely on it. It uses the testing stack names. The `alpine` image is pulled by the `docker run`
    line.

    ```bash
    cd deploy/testing
    BK="$HOME/neurogirder-backup-$(date +%Y%m%d-%H%M)"   # outside the repository
    umask 077                                            # the files are readable by you only
    mkdir -p "$BK"

    docker compose stop girder celery-worker diadema-pull-worker       # stop the writers
    docker exec diadema-test-mongodb mongodump --archive --gzip > "$BK/mongo.archive.gz"
    docker run --rm -v diadema-test-girder-assetstore:/src:ro -v "$BK":/dst \
        alpine tar czf /dst/assetstore.tar.gz -C /src .
    cp .env "$BK/env"
    docker compose start girder celery-worker diadema-pull-worker     # start them again
    ```

    Then check the files: `ls -lh "$BK"`, and `tar tzf "$BK/assetstore.tar.gz" | head`.

Things to know before you run it:

- The dump contains user accounts, password hashes and worker secrets. Keep `$BK` private and never commit it.
- The `.env` copy holds the passwords. Do not copy it to a shared place.
- For the full stack, also archive the `diadema-full-certs` volume, or the CA changes at the next restart.
- Restoring is not described here yet. Test a restore on a copy before you need it.

!!! warning "To verify"
    The backup procedure above has not been run. Check it before you publish it as a supported procedure.

## You should now see

- After an upgrade: `docker compose ps` shows the containers `Up` (or `healthy` for Girder), and the workers pass
  **Test** in the admin page.
- After a backup: the files in the backup folder are not empty, and `tar tzf` lists the assetstore files.
