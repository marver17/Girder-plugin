# Full deployment

Complete stack behind nginx (TLS). Start: `cp .env.example .env`, fill it in, `docker compose up -d --build`
(see also the main README).

## Workers to install

Girder, MongoDB, Redis, RabbitMQ, the generic worker and nginx always start. The compute workers are Compose
profiles, chosen with `COMPOSE_PROFILES` in `.env`:

| Profile | Service |
|---|---|
| `mriqc` | `diadema-pull-worker` |
| `validator` | `bids-validator-worker` |

A `.env` without `COMPOSE_PROFILES` starts no worker (recommended: `mriqc,validator`). Removing a profile
does not stop a container that is already running: `docker compose --profile <name> rm -sf <service>`.

## Admin password

`GIRDER_ADMIN_PASSWORD` has no default: if the admin must be created (first start, no other admin) or
reset (`GIRDER_ADMIN_RESET_PASSWORD=true`) and the variable is empty or equals `changeme_admin`, the bootstrap
fails and Girder does not start (`docker compose logs girder`). An installation already created with the old
default keeps that password: change it from Girder.

## Ports on the host

| Port | Service | Reachable from |
|---|---|---|
| `NGINX_PORT` (80) | nginx, redirect to HTTPS | network |
| `NGINX_HTTPS_PORT` (443) | nginx, the only application entry point | network |
| 8081 | Girder direct over HTTP, without TLS (debug) | `127.0.0.1` only |
| `RABBITMQ_MGMT_PORT` (15672) | RabbitMQ Management | `127.0.0.1` only |

Workers and healthchecks do not use 8081. From another machine: `ssh -L 8081:localhost:8081 user@server`.

## TLS certificate

On the first start `init-certs` generates an internal CA (10 years) and the server certificate (825 days). The SAN
contains `nginx`, `localhost`, `127.0.0.1`, `DIADEMA_PUBLIC_HOST` (the name browsers and workers use to reach the
stack; default `localhost`) and the DNS names in `DIADEMA_EXTRA_SAN` (comma separated; no IP addresses).
Set them in `.env` **before the first start**.

To extract the CA, to import it into the browser or give it to a worker or client (`REQUESTS_CA_BUNDLE=./ca.crt`):

```bash
docker compose cp nginx:/etc/nginx/certs/ca.crt ./ca.crt
```

If `server.crt` exists it is not generated again: changing the two variables has no effect and there is no automatic
renewal at expiry. To regenerate (the CA changes too: give the new `ca.crt` to browsers, clients and remote
workers again):

```bash
docker compose run --rm --no-deps init-certs rm /certs/server.crt
docker compose up -d --force-recreate
```

For remote workers, `REQUESTS_CA_BUNDLE` and the `ca.crt` volume are commented lines in
`deploy/remote-worker/compose.pull.yml`; in this compose file they are already active.

## Worker registration

Until a worker is registered its jobs stay queued. As admin, BIDS Hive page, Workers section:

| URL | tool | secret in `.env` | service |
|---|---|---|---|
| `http://diadema-pull-worker:8000` | `mriqc`, `mriqc-group` | `DIADEMA_WORKER_SECRET` | `diadema-pull-worker` |
| `http://bids-validator-worker:8000` | `bids-validator` | `BIDS_VALIDATOR_WORKER_SECRET` | `bids-validator-worker` |

For each one: URL and tools as above, **Save**, copy the secret shown into `.env`,
`docker compose up -d <service>`, then **Test** and **Approve** the manifests (repeat when an update
changes the manifest). FreeSurfer, LST-AI and workers on another host: `deploy/remote-worker/` and
`docs/adding-a-worker.md`.

## Free space reserved by the assetstore

With less than **10 GB free** on the assetstore disk Girder refuses uploads, including the workers' derivative
uploads (`Assetstore is unavailable or has insufficient free space`). The threshold is in MiB in the variable
`GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES` (default 10240; `0` or an invalid value mean the default).
To change it, add it to the `environment` of the `girder` service in `docker-compose.yml`
(putting it only in `.env` is not enough) and recreate the service with `docker compose up -d girder`:

```yaml
GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES: "2048"
```
