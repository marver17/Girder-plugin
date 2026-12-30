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

3. Rebuild and restart the stack:

    ```bash
    cd deploy/full
    docker compose up -d --build
    ```

    The tool workers are Compose profiles. An older `.env` has no `COMPOSE_PROFILES` line, and then no worker is
    rebuilt or started. Add the line first, for example `COMPOSE_PROFILES=mriqc,validator`
    ([Choose the workers](deployments.md#choose-the-workers)).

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

## Upgrade from alpha 1 (1.0.0b1)

Do this in addition to the steps above. **You need:** an admin account, and a shell on every worker host.

!!! danger "Old workers stop working"
    The old routes for Celery jobs (`PUT processing`, forced cancel, stuck-job cleanup) and the `/diadema_pipeline`
    alias of `/bids_hive` are removed. A worker built before the change does not work any more: rebuild it.

1. Before you update, wait for queued and running jobs to finish.
2. Update Girder ([Upgrade](#upgrade), steps 1 to 3).
3. Rebuild **every** worker image and restart the workers (step 4). The MRIQC worker is covered by
   [Remote workers](remote-workers.md). Rebuild FreeSurfer and LST-AI only if you run one:

    - On a Docker host, from the repository root. Then start the container again as you did before:

        ```bash
        docker build -f freesurfer-worker/Dockerfile.push -t <your-freesurfer-image> .   # if you run one
        docker build -f lst-worker/Dockerfile.push -t <your-lstai-image> .               # if you run one
        ```

    - On Kubernetes, use the [build inside the cluster](kubernetes.md#5-build-and-push-the-images) with the names
      `freesurfer-worker` or `lstai-worker`. Then write the new image digests in your overlay
      ([Kubernetes](kubernetes.md#worker-images-memory-and-secrets)).

4. If a worker address or script still uses `/diadema_pipeline`, change it to `/bids_hive`.
5. Give each worker at least the memory its tool asks for: MRIQC 12 GiB, and FreeSurfer 30 GiB if you run one. A
   worker with less gets no job of that tool ([My job stays queued](../troubleshooting.md#my-job-stays-queued)).
6. Open the [Workers](../admin/workers.md) page. Click **Approve** for the new manifests: **MRIQC v7**, and
   **FreeSurfer v5** if you run one.

You should now see `manifest v7 approved` on the MRIQC worker row, and `manifest v5 approved` on the FreeSurfer worker
row if you run one.

Folders named `sub_...` or `ses_...` are no longer read as subjects and sessions: use a hyphen.

!!! warning "To verify"
    This upgrade path was written from the changelog and was not run.

## Rollback

The guide has no tested rollback procedure. To go back, restore the backup taken before the upgrade (see below), check
out the previous version of the repository, and rebuild. Test this on a copy first.

!!! warning "To verify"
    No rollback was run.

## Backup

Back up three things: the database, the assetstore and the secrets. The database and the assetstore must match each
other, so stop the Girder services while you copy them.

| What | Volume, container or file |
|---|---|
| Database | container `diadema-full-mongodb` |
| Assetstore (uploads and results) | volume `diadema-full-girder-assetstore` |
| Internal CA | volume `diadema-full-certs` |
| Secrets | `deploy/full/.env` |
| Secrets of a remote Docker worker (on the worker host) | `deploy/remote-worker/.env` |

On Kubernetes, also keep the secret files and the Secrets you created:

- `deploy/k8s/overlays/<name>/`: `.env`, `certs/` and `registry.json`.
- The Secret `freesurfer-license` (or your license file), if you use FreeSurfer.
- `deploy/remote-worker/k8s/secret.yaml`, for a remote worker.

!!! warning "Procedure to try, not run"
    This procedure was written from the compose files and has **not** been run. Run it on a test host first, and check
    the archive before you rely on it. It uses the names of `deploy/full`. The `alpine` image is pulled by the `docker run`
    line.

    ```bash
    cd deploy/full
    BK="$HOME/neurogirder-backup-$(date +%Y%m%d-%H%M)"   # outside the repository
    umask 077                                            # the files are readable by you only
    mkdir -p "$BK"

    docker compose stop girder celery-worker diadema-pull-worker       # stop the writers
    docker exec diadema-full-mongodb mongodump --archive --gzip > "$BK/mongo.archive.gz"
    docker run --rm -v diadema-full-girder-assetstore:/src:ro -v "$BK":/dst alpine \
        sh -c "umask 077; tar czf /dst/assetstore.tar.gz -C /src . && chown $(id -u):$(id -g) /dst/assetstore.tar.gz"
    cp .env "$BK/env"
    docker compose start girder celery-worker diadema-pull-worker     # start them again
    ```

    Then check the files: `ls -lh "$BK"`, and `tar tzf "$BK/assetstore.tar.gz" | head`.

!!! danger "The archive contains patient images"
    `assetstore.tar.gz` holds the images of patients, and the dump holds their metadata. Encrypt the backup before you
    copy it to another disk or machine.

Things to know before you run it:

- The dump contains user accounts, password hashes and worker secrets. Keep `$BK` private and never commit it.
- The `.env` copy holds the passwords. Do not copy it to a shared place.
- Also archive the `diadema-full-certs` volume, or the CA changes at the next restart.
- Restoring is not described here yet. Test a restore on a copy before you need it.

!!! warning "To verify"
    The backup procedure above has not been run. Check it before you publish it as a supported procedure.

## You should now see

- After an upgrade: `docker compose ps` shows the containers `Up` (or `healthy` for Girder), and the workers pass
  **Test** in the admin page.
- After a backup: the files in the backup folder are not empty, and `tar tzf` lists the assetstore files.
