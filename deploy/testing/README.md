# BIDS Hive – Deploy Testing

Configurazione Docker Compose simil-produzione per la fase di testing.
Avvia tutti i servizi automaticamente con `docker compose up -d`.

A differenza del setup di sviluppo (`docker-compose.yml` in radice), qui:

- Girder parte come **processo non interattivo** (nessun bash manuale)
- Il celery worker generico è un **container separato** da Girder
- Tutti i segreti sono in un file **`.env`**
- I container non espongono porte interne all'host (solo Girder su `GIRDER_PORT`)

---

## Struttura

```
deploy/testing/
├── .env.example            ← template variabili d'ambiente
├── .env                    ← (da creare, non committare)
├── docker-compose.yml
├── entrypoint-girder.sh    ← installa plugin + avvia girder/worker
└── README.md
```

---

## Setup iniziale

### 1. Variabili d'ambiente

```bash
cd deploy/testing
cp .env.example .env
# Modifica almeno le password:
#   RABBITMQ_PASS
#   GIRDER_ADMIN_PASSWORD   (obbligatoria, vedi sotto)
```

`GIRDER_ADMIN_PASSWORD` non ha un valore predefinito: se l'admin va creato (primo avvio, nessun altro admin) o
reimpostato (`GIRDER_ADMIN_RESET_PASSWORD=true`) e la variabile e' vuota o vale `changeme_admin`, il bootstrap
fallisce e Girder non parte (`docker compose logs girder`). Un'installazione gia' creata col vecchio default
conserva quella password: cambiarla da Girder.

### 2. Build frontend

```bash
# Dalla root del progetto:
bash build-frontend.sh
```

### 3. Avvio

```bash
cd deploy/testing
docker compose up -d
```

### 4. Registrazione del worker MRIQC

MRIQC (26.1.1) gira sul worker push `diadema-pull-worker`; finche' non e' registrato i job restano in coda.

1. Da admin, pagina BIDS Hive, sezione Workers: nome a scelta, URL `http://diadema-pull-worker:8000`,
   tool `mriqc` e `mriqc-group`.
2. Copia il secret mostrato in `DIADEMA_WORKER_SECRET` nel file `.env`.
3. `docker compose up -d diadema-pull-worker`
4. Nella stessa pagina: Test, poi Approve dei manifest `mriqc` e `mriqc-group` (da ripetere quando
   un aggiornamento cambia il manifest).

### 5. Registrazione del worker di validazione BIDS

Nella stessa sezione Workers: URL `http://bids-validator-worker:8000`, tool `bids-validator`, **Save**; secret in
`BIDS_VALIDATOR_WORKER_SECRET` nel `.env`, `docker compose up -d bids-validator-worker`, poi Test e Approve.

FreeSurfer e LST-AI non sono in questo stack: si registrano come gli altri worker
(`docs/aggiungere-un-worker.md`). Dopo l'aggiornamento da una versione con i worker Celery,
`docker compose up -d --remove-orphans` toglie i container vecchi.

---

## Servizi

| Container                           | Funzione                   | Coda Celery     |
| ----------------------------------- | -------------------------- | --------------- |
| `diadema-test-mongodb`              | Database Girder            | –               |
| `diadema-test-redis`                | Notifiche real-time Girder | –               |
| `diadema-test-rabbitmq`             | Message broker Celery      | –               |
| `diadema-test-girder`               | Girder HTTP server         | –               |
| `diadema-test-celery-worker`        | Worker Girder generico     | `celery,local`  |
| `diadema-test-pull-worker`          | Worker MRIQC 26 (push)     | – (HTTP)        |
| `diadema-test-bids-validator-worker` | Worker bids-validator     | – (HTTP)        |

---

## Porte esposte sull'host

| Servizio            | Porta default | Variabile `.env`     |
| ------------------- | ------------- | -------------------- |
| Girder UI / API     | `8080`        | `GIRDER_PORT`        |
| RabbitMQ Management (solo `127.0.0.1`) | `15672` | `RABBITMQ_MGMT_PORT` |

MongoDB e Redis **non** sono esposti sull'host (accesso solo tra container).

---

## Verifica post-avvio

### Stato dei container

```bash
docker compose ps
```

Tutti i container devono risultare `healthy` (o `running` per quelli senza healthcheck).

### Bootstrap automatico (admin + assetstore + settings)

Il bootstrap viene eseguito automaticamente all'avvio di `girder` prima
di `girder serve`. Verifica i log:

```bash
docker compose logs girder | grep -E '\[bootstrap\]|Bootstrap'
```

Output atteso:

```
[bootstrap] INFO: Created filesystem assetstore 'Primary Assetstore' at /data/assetstore
[bootstrap] INFO: Set setting 'core.brand_name'
[bootstrap] INFO: Set setting 'core.registration_policy'
[bootstrap] INFO: Set setting 'core.email_verification'
[bootstrap] INFO: Set setting 'core.enable_password_login'
[bootstrap] INFO: Created admin user 'admin'
```

> Se Girder era già configurato (riavvio) il bootstrap è idempotente:
> non ricrea l'utente né l'assetstore, stampa solo messaggi `DEBUG`.

### API Girder raggiungibile

```bash
curl -s http://localhost:8080/api/v1/system/version | python3 -m json.tool
```

### Login admin via API

```bash
# curl chiede la password (non scriverla sulla riga di comando)
curl -s -u admin \
  http://localhost:8080/api/v1/user/me | python3 -m json.tool
```

Deve restituire il profilo con `"admin": true`.

### Assetstore configurato

```bash
curl -s -u admin \
  http://localhost:8080/api/v1/assetstore | python3 -m json.tool
```

Deve restituire un array con almeno un assetstore `"current": true`.

### Plugin registrati

```bash
curl -s -u admin \
  http://localhost:8080/api/v1/system/plugins | python3 -m json.tool
```

Verifica che `oauth2`, `nifti_viewer` e `bids_hive` e `bids_import` siano presenti
nell'elenco dei plugin abilitati.

### Coda Celery attiva

```bash
docker compose exec celery-worker \
  celery -A girder_worker.app inspect ping
```

---

## Comandi utili

```bash
# Stato di tutti i container
docker compose ps

# Log in tempo reale
docker compose logs -f girder
docker compose logs -f celery-worker
docker compose logs -f diadema-pull-worker

# Riavviare solo un servizio
docker compose restart girder

# Rebuild immagine + riavvio (dopo modifiche al Dockerfile)
docker compose up -d --build girder

# Fermare tutto (mantiene i volumi)
docker compose down

# Fermare e distruggere anche i dati
docker compose down -v
```

---

## Note

### Spazio libero riservato dall'assetstore

Con meno di **10 GB liberi** sul disco dell'assetstore Girder rifiuta gli upload, anche quelli dei derivati
dei worker (`Assetstore is unavailable or has insufficient free space`). La soglia e' in MiB nella variabile
`GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES` (predefinita 10240; `0` o un valore non valido valgono il
predefinito). Per cambiarla, aggiungerla all'`environment` del servizio `girder` in `docker-compose.yml`
(metterla solo in `.env` non basta) e ricrearlo con `docker compose up -d girder`:

```yaml
GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES: "2048"
```

### Plugin installati automaticamente

All'avvio il container Girder esegue `entrypoint-girder.sh` che installa
i plugin da `/workspace/` (installazione normale, senza editable mode):

```
oauth2
nifti_viewer
bids_hive
bids_import
```

I pacchetti vengono cachati nel volume `diadema-test-girder-data`
(`/home/girder/.local`) per velocizzare i riavvii successivi.

### Codice sorgente montato

Il sorgente del workspace è montato nei container di Girder e del worker generico: dopo una modifica Python basta
`docker compose restart girder celery-worker`.

### Build immagini worker

L'immagine `diadema-pull-worker` contiene nipreps/mriqc completo: il primo build richiede diversi minuti, i
successivi usano la cache Docker.
