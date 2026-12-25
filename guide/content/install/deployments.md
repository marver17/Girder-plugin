# Testing and full deployments

**You need:** a host with Docker and Compose, a shell, and a `.env` file for the stack you choose. For the full
stack you also need a DNS name or the IP of the host, because the server certificate is issued for it.

| Stack | Folder | Access | Use |
|---|---|---|---|
| Testing | `deploy/testing` | Girder on `GIRDER_PORT` (default 8080), plain HTTP on all interfaces | Production-like, inside a trusted network |
| Full | `deploy/full` | nginx on ports 80 (redirect) and 443 (HTTPS), TLS with an internal CA | Served to other machines and remote workers |

Both stacks include two workers: the MRIQC worker (`diadema-pull-worker`) and the BIDS validator
(`bids-validator-worker`). You register them in the admin page, after the first start (see
[Register the workers](#register-the-workers)). The FreeSurfer and LST-AI workers are not in either stack: register
them separately ([Remote workers](remote-workers.md)).

## Admin password

`GIRDER_ADMIN_PASSWORD` has no default. Set it to your own value before the first start.

- When the admin account is created, or reset with `GIRDER_ADMIN_RESET_PASSWORD=true`, an empty value or
  `changeme_admin` stops the bootstrap, and Girder does not start. The reason is in the log:
  `docker compose logs girder`.
- An existing installation is not blocked. If it still has the old default password, change it in Girder.

## Testing stack

1. Create the environment file and set the secrets:

    ```bash
    cd deploy/testing
    cp .env.example .env
    ```

    Edit `.env`. Set `RABBITMQ_PASS` and `GIRDER_ADMIN_PASSWORD` to your own values. Do not keep the `changeme_...`
    placeholders.
2. Build the web clients from the repository root:

    ```bash
    cd ../..
    bash build-frontend.sh
    cd deploy/testing
    ```

3. Start the stack:

    ```bash
    docker compose up -d --build
    ```

4. Open `http://<host>:<GIRDER_PORT>` (default `http://localhost:8080`).

The `girder` container runs `bootstrap_girder.py` at every start. It creates:

- the admin account from `GIRDER_ADMIN_LOGIN` and `GIRDER_ADMIN_PASSWORD` (if it does not exist yet),
- the filesystem assetstore at `GIRDER_ASSETSTORE_PATH` (default `/data/assetstore`),
- the brand name, the registration policy (`closed`) and the password-login setting.

Sign in with `GIRDER_ADMIN_LOGIN`. You do not need to register the first account.

!!! danger "Port 8080 is open on all interfaces"
    The testing stack serves Girder over plain HTTP on every network interface. Limit port `GIRDER_PORT` with a
    firewall, or use the full stack, before the host is reachable from a network.

!!! note "Changing the admin password"
    The bootstrap sets the password only when the account is created or when `GIRDER_ADMIN_RESET_PASSWORD=true`.
    To apply a new value, set the new `GIRDER_ADMIN_PASSWORD`, set `GIRDER_ADMIN_RESET_PASSWORD=true`, restart
    `girder`, then set it back to `false`.

You should now see the Girder sign-in page. Check the bootstrap in the logs:

```bash
docker compose logs girder | grep -E '\[bootstrap\]'
```

## Full stack

1. Create the environment file and set the same secrets as above, plus the host names of the certificate. Set them
   **before the first start**:
    - `DIADEMA_PUBLIC_HOST`: the name users type in the browser (default `localhost`).
    - `DIADEMA_EXTRA_SAN`: optional, more DNS names separated by commas. Use names, not IP addresses.

    ```bash
    cd deploy/full
    cp .env.example .env
    ```

2. Start the stack:

    ```bash
    docker compose up -d --build
    ```

3. The `init-certs` service creates an internal CA (valid 10 years) and a server certificate (valid 825 days) in the
   `certs` volume. It runs once. If `server.crt` exists, it is not regenerated, so changing `DIADEMA_PUBLIC_HOST` or
   `DIADEMA_EXTRA_SAN` later has no effect, and there is no automatic renewal.
4. Export the CA and trust it on every client that connects from outside:

    ```bash
    docker compose cp nginx:/etc/nginx/certs/ca.crt ./ca.crt
    ```

    Import `ca.crt` in the operating system or browser trust store. For Python, the command line and the remote
    workers, set `REQUESTS_CA_BUNDLE` to the path of `ca.crt`.
5. Open `https://<DIADEMA_PUBLIC_HOST>` (or the host name you set).

You should now see the Girder site over HTTPS. The browser shows a certificate warning until you trust `ca.crt`.

!!! warning "To verify"
    The certificate rotation below was not run.

To issue a new server certificate for other names, remove the old one and recreate the stack. This also creates a
**new CA**: give the new `ca.crt` to every browser, client and remote worker.

```bash
docker compose run --rm --no-deps init-certs rm /certs/server.crt
docker compose up -d --force-recreate
```

## Register the workers

Until a worker is registered, its jobs stay in the queue. Do this once per worker, in the admin page **BIDS Hive**,
section **Workers**:

| Worker | URL | Tools | Secret in `.env` | Service |
|---|---|---|---|---|
| MRIQC | `http://diadema-pull-worker:8000` | `mriqc`, `mriqc-group` | `DIADEMA_WORKER_SECRET` | `diadema-pull-worker` |
| BIDS validator | `http://bids-validator-worker:8000` | `bids-validator` | `BIDS_VALIDATOR_WORKER_SECRET` | `bids-validator-worker` |

For each worker:

1. Enter the name, the URL and the tools, tick **Enabled**, and click **Save configuration**. Copy the secret that appears.
2. Put the secret in `.env` (the variable from the table), then start the service:

    ```bash
    docker compose up -d <service>
    ```

3. Click **Test**, then **Approve** each manifest of the worker. Repeat **Test** and **Approve** after an update that
   changes a manifest.

You should now see the worker in the table with a successful **Test**, and its tools' manifests marked as approved.

## Assetstore free space

Girder refuses uploads, and the results that workers send back, when the assetstore disk has less free space than the
reserve. The default reserve is 10 GiB (`GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES=10240`). A job that hits the
limit ends in error ([Follow a job and read an error](../user/jobs-errors.md)).

To change the reserve, add the variable to the `environment:` of the `girder` service in the compose file of your stack
(`deploy/testing/docker-compose.yml` or `deploy/full/docker-compose.yml`), then recreate the service:

```yaml
GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES: "2048"
```

```bash
docker compose up -d girder
```

Putting the variable only in `.env` does not reach the container.

!!! warning "To verify"
    The reserve was read from the Girder source and the deploy READMEs. The restart with a changed reserve was not run.

## Ports to firewall

| Port | Stack | Reachable from |
|---|---|---|
| `GIRDER_PORT` (8080) | testing | every interface, plain HTTP |
| `NGINX_PORT` (80), `NGINX_HTTPS_PORT` (443) | full | the network (80 only redirects to 443) |
| 8081 | full: Girder in plain HTTP, for debugging | `127.0.0.1` only |
| `RABBITMQ_MGMT_PORT` (15672) | testing and full | `127.0.0.1` only |

To reach a `127.0.0.1` port from another machine, use an SSH tunnel, for example
`ssh -L 8081:localhost:8081 <user>@<server>`, or `ssh -L 15672:localhost:15672 <user>@<server>` for RabbitMQ.
The workers do not use port 8081.

## Names in the admin pages

The admin page is called **BIDS Hive**. The service names and some settings keep the old name `diadema`, because
registered worker URLs use them (for example `http://diadema-pull-worker:8000`). Keep those names.

## Next

- Register a worker: [Workers](../admin/workers.md) and [Remote workers](remote-workers.md)
- Keep the stack up to date and back it up: [Upgrade and backup](upgrade-backup.md)
