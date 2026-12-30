# Deploy full

Stack completo dietro nginx (TLS). Avvio: `cp .env.example .env`, compilarlo, `docker compose up -d --build`
(vedi anche il README principale).

## Worker da installare

Girder, MongoDB, Redis, RabbitMQ, il worker generico e nginx partono sempre. I worker di calcolo sono profili
Compose, scelti con `COMPOSE_PROFILES` nel `.env`:

| Profilo | Servizio |
|---|---|
| `mriqc` | `diadema-pull-worker` |
| `validator` | `bids-validator-worker` |

Un `.env` senza `COMPOSE_PROFILES` non avvia nessun worker (consigliato: `mriqc,validator`). Togliere un profilo
non ferma il container gia' avviato: `docker compose --profile <nome> rm -sf <servizio>`.

## Password dell'admin

`GIRDER_ADMIN_PASSWORD` non ha un valore predefinito: se l'admin va creato (primo avvio, nessun altro admin) o
reimpostato (`GIRDER_ADMIN_RESET_PASSWORD=true`) e la variabile e' vuota o vale `changeme_admin`, il bootstrap
fallisce e Girder non parte (`docker compose logs girder`). Un'installazione gia' creata col vecchio default
conserva quella password: cambiarla da Girder.

## Porte sull'host

| Porta | Servizio | Raggiungibile da |
|---|---|---|
| `NGINX_PORT` (80) | nginx, redirect a HTTPS | rete |
| `NGINX_HTTPS_PORT` (443) | nginx, unico ingresso applicativo | rete |
| 8081 | Girder diretto in HTTP, senza TLS (debug) | solo `127.0.0.1` |
| `RABBITMQ_MGMT_PORT` (15672) | RabbitMQ Management | solo `127.0.0.1` |

Worker e healthcheck non usano la 8081. Da un'altra macchina: `ssh -L 8081:localhost:8081 utente@server`.

## Certificato TLS

Al primo avvio `init-certs` genera una CA interna (10 anni) e il certificato del server (825 giorni). Il SAN
contiene `nginx`, `localhost`, `127.0.0.1`, `DIADEMA_PUBLIC_HOST` (nome con cui browser e worker raggiungono lo
stack; default `localhost`) e i nomi DNS di `DIADEMA_EXTRA_SAN` (separati da virgola; niente indirizzi IP).
Impostarli nel `.env` **prima del primo avvio**.

Per estrarre la CA da importare nel browser o da dare a un worker o client (`REQUESTS_CA_BUNDLE=./ca.crt`):

```bash
docker compose cp nginx:/etc/nginx/certs/ca.crt ./ca.crt
```

Se `server.crt` esiste non viene rigenerato: cambiare le due variabili non ha effetto e alla scadenza non c'e'
rinnovo automatico. Per rigenerare (cambia anche la CA: ridistribuire `ca.crt` a browser, client e worker remoti):

```bash
docker compose run --rm --no-deps init-certs rm /certs/server.crt
docker compose up -d --force-recreate
```

Per i worker remoti, `REQUESTS_CA_BUNDLE` e il volume di `ca.crt` sono righe commentate in
`deploy/remote-worker/compose.pull.yml`; in questo compose sono gia' attive.

## Registrazione dei worker

Finche' un worker non e' registrato i suoi job restano in coda. Da admin, pagina BIDS Hive, sezione Workers:

| URL | tool | secret nel `.env` | servizio |
|---|---|---|---|
| `http://diadema-pull-worker:8000` | `mriqc`, `mriqc-group` | `DIADEMA_WORKER_SECRET` | `diadema-pull-worker` |
| `http://bids-validator-worker:8000` | `bids-validator` | `BIDS_VALIDATOR_WORKER_SECRET` | `bids-validator-worker` |

Per ciascuno: URL e tool come sopra, **Save**, copiare il secret mostrato nel `.env`,
`docker compose up -d <servizio>`, poi **Test** e **Approve** dei manifest (da ripetere quando un aggiornamento
cambia il manifest). FreeSurfer, LST-AI e worker su un altro host: `deploy/remote-worker/` e
`docs/aggiungere-un-worker.md`.

## Spazio libero riservato dall'assetstore

Con meno di **10 GB liberi** sul disco dell'assetstore Girder rifiuta gli upload, anche quelli dei derivati
dei worker (`Assetstore is unavailable or has insufficient free space`). La soglia e' in MiB nella variabile
`GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES` (predefinita 10240; `0` o un valore non valido valgono il
predefinito). Per cambiarla, aggiungerla all'`environment` del servizio `girder` in `docker-compose.yml`
(metterla solo in `.env` non basta) e ricrearlo con `docker compose up -d girder`:

```yaml
GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES: "2048"
```
