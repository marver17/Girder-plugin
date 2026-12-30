# Development stack

**You need:** the repository, Docker Compose, Node.js and npm on the host (only for `build-frontend.sh`), and a free
port 8080. This stack is for development. Girder runs the plugins installed in its image.

## Steps

1. Clone the repository and go to its root.
2. Create the environment file:

    ```bash
    cp .env.example .env
    ```

    Edit `.env` and set `RABBITMQ_PASS`. The stack does not create an admin account: see step 6.
3. Start the stack. The image builds the plugins and their web clients:

    ```bash
    docker compose up --build
    ```

    Add `-d` to run it in the background.
4. Open <http://localhost:8080> in the browser.
5. Create the first account on the sign-in page (**Register**). On a new database the first account becomes the
   site administrator. The registration policy is *open* by default.
6. Create the assetstore once, because the stack does not create one:
    1. Sign in as the administrator and open **Admin console**.
    2. Open **Assetstores** and create a **Filesystem** assetstore.
    3. Set the root path to `/data/assetstore`. This is the volume the `girder` container mounts.
    4. Make it the current assetstore.

!!! warning "To verify"
    Steps 5 and 6 come from the Girder source (first user is admin) and the compose file (volume path). The labels of
    the Assetstores page were not captured on screen. Check them on a fresh stack.

## After you change the code

The `girder` container runs the plugins that were installed when its image was built. Editing the files on the host
does not change what runs. Rebuild the Girder containers:

```bash
docker compose up -d --build girder girder-worker
```

The image also builds the web clients of the plugins, so a change to a `.js` file needs the same rebuild.
`bash build-frontend.sh` builds the bundles on the host, for a quick check. It does not update the running stack.

For a quicker loop you can reinstall one plugin from the mounted repository, then restart Girder. If the plugin has
a web client, run `bash build-frontend.sh <plugin>` on the host first: the bundle is not in the repository.

```bash
docker compose exec girder pip install --no-deps --force-reinstall /workspace/<plugin>
docker compose restart girder
```

The restart keeps the reinstalled plugin. Recreating the container goes back to the code in the image.

!!! warning "To verify"
    This reinstall was not run for this guide.

## Containers

| Container | Role | Started by default |
|---|---|---|
| `girder` | Web server and REST API on port 8080 | yes |
| `girder-worker` | Girder's own jobs (`celery` and `local` queues) | yes |
| `mongodb`, `redis`, `rabbitmq` | Database, notifications, Girder's queues | yes |
| `diadema-pull-worker` | MRIQC worker (push) | yes, but it exits until its secret is set |
| `bids-validator-worker` | Validator worker (push) | yes, but it exits until its secret is set |
| `freesurfer-hive-worker` | FreeSurfer worker | only with `--profile freesurfer` |
| `lstai-hive-worker` | LST-AI worker | only with `--profile lstai` |

Workers that need a secret (`DIADEMA_WORKER_SECRET`, `BIDS_VALIDATOR_WORKER_SECRET`, `FREESURFER_WORKER_SECRET`,
`LSTAI_WORKER_SECRET`) read it from `.env`. Register the worker in Girder first, copy the secret it shows, paste it
into `.env`, then recreate the service:

```bash
docker compose up -d diadema-pull-worker
```

Start an optional worker with its profile, for example:

```bash
docker compose --profile lstai up -d --build lstai-hive-worker
```

Ports: Girder is published on `8080` on all network interfaces. MongoDB, Redis, RabbitMQ (`5672`, `15672`) are
bound to `127.0.0.1` only.

## You should now see

- The Girder sign-in page at <http://localhost:8080>.
- After sign-in, the **Plugins** page of the admin console lists *BIDS Hive*, *BIDS Import*, *NIfTI Viewer* and
  *OAuth2 Login*.

## Next

- Register the workers: [Workers](../admin/workers.md)
- Upload data: [Upload and validate a dataset](../user/upload-validate.md)
