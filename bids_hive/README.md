# girder-bids-hive

Plugin Girder v5 per l'orchestrazione di tool di analisi neuroimaging:

- **MRIQC** – quality control di immagini MRI strutturali/funzionali
- **FreeSurfer recon-all** – segmentazione corticale e subcorticale
- **LST-AI** – segmentazione delle lesioni della sostanza bianca

Ogni tool gira su un worker `hive_worker` registrato per URL (job via HTTP, senza broker), descritto da un manifest che l'admin approva. Il pannello UI si inietta in Girder nella view di ogni item NIfTI.

---

## Architettura

```
Girder (HTTP API)
  └── DiademaResource  (REST endpoints)
        ├── POST /session/:folderId/run|cancel|reset/:toolId  → lancio, cancel e reset a livello sessione
        ├── POST /job/:jobId/force_cancelled  → forza status=CANCELLED via MongoDB
        ├── PUT  /:id/processing/:toolId      → aggiorna metadati elaborazione
        ├── GET  /cohort, /cohort/datasets    → ricerca coorte e dataset leggibili
        ├── POST /cleanup_stuck_jobs          → pulisce job bloccati
        ├── GET  /settings                    → legge settings del plugin
        └── PUT  /settings                    → aggiorna settings del plugin

Job `handler="diadema_pull"` (pull_jobs.py)
  └── consegnati ai worker di `diadema.workers`, o presi da loro (mode: pull)
```

I worker comunicano solo con l'API REST di Girder, con il token del job. I risultati vengono salvati nel campo `item.diadema` e i file caricati nella struttura BIDS.

---

## Requisiti

- Python ≥ 3.10
- Girder ≥ 5.0.0a1
- girder-worker ≥ 5.0.0a1
- girder-plugin-worker ≥ 5.0.0a1
- girder-client ≥ 5.0.0a1
- Node.js ≥ 18 (solo per build frontend)
- RabbitMQ (solo per le code `celery` e `local` di Girder)
- MongoDB (usato da Girder)

---

## Installazione

### 1. Build del frontend

```bash
cd girder_bids_hive/web_client
npm install
npm run build
```

I file compilati vengono messi in `web_client/dist/` e inclusi nel package Python grazie alla sezione `[tool.setuptools.package-data]` in `pyproject.toml`.

### 2. Installazione del plugin Python

```bash
pip install girder-bids-hive
# oppure in sviluppo:
pip install -e /path/to/bids_hive
```

### 3. Attivazione in Girder

Riavviare Girder — il plugin viene caricato automaticamente tramite l'entry point:

```
[project.entry-points."girder.plugin"]
bids_hive = "girder_bids_hive:DiademaPlugin"
```

Il file JS compilato viene servito da Girder su:
`/static/built/plugins/bids_hive/bids-hive.umd.cjs`

---

## Docker Compose

I servizi worker sono definiti in `docker-compose.yml` (root), `deploy/testing/`, `deploy/full/` e
`deploy/remote-worker/`; variabili e registrazione in `docs/aggiungere-un-worker.md`.

---

## Struttura dati: `item.diadema`

Ogni item NIfTI elaborato accumula metadati nel campo `diadema`:

```json
{
  "diadema": {
    "mriqc": {
      "status": "success",
      "jobId": "...",
      "startTime": "2024-01-01T00:00:00",
      "endTime": "2024-01-01T00:05:00",
      "folderId": "...",
      "participantLabel": "001"
    },
    "freesurfer": {
      "status": "running",
      "jobId": "...",
      "startTime": "2024-01-01T00:00:00",
      "participantLabel": "001"
    },
    "lstai": {
      "status": "error",
      "jobId": "...",
      "error": "..."
    }
  }
}
```

Valori possibili di `status`: `inactive`, `queued`, `running`, `success`, `error`, `cancelled`, `cancelling`.

---

## REST API

### `POST /api/v1/bids_hive/session/:folderId/run/:toolId`

Avvia un'elaborazione su una sessione BIDS (accesso WRITE sulla cartella). Cancel e reset: `.../session/:folderId/cancel|reset/:toolId`; con `jobId` il cancel annulla solo se quel job e' ancora il corrente (409 altrimenti).
`toolId` ∈ `{mriqc, freesurfer, lstai}`

**Risposta:** `{job_id, session_folder_id, tool, status, variant, folder}`. FreeSurfer e LST-AI richiedono il manifest approvato (400 altrimenti).

Parametri di F4: `variant` (lettere e cifre; vuoto = impronta dei parametri), `replace` (senza, un lancio su risultati
esistenti e' un 409 con `extra.code = results_exist`), `dryRun` (solo il piano: cartella, parametri, cosa verrebbe
sostituito). Nel batch: `params.variant`, `replace` e `dryRun` nel corpo (il dry-run conta `wouldQueue` e
`wouldSkip`). `mriqc-group`: `variant=-` indica `derivatives/mriqc` di prima delle varianti.

---

### `POST /api/v1/bids_hive/job/:jobId/force_cancelled`

Solo per i job delle vecchie run Celery: forza lo stato a `CANCELLED (5)` con un aggiornamento diretto MongoDB.

---

### `POST /api/v1/bids_hive/cleanup_stuck_jobs`

Marca ERROR i job delle vecchie run Celery rimasti in `QUEUED (1)`, `RUNNING (2)` o `CANCELING (824)` e passa il reaper sui job attuali. Richiede privilegi di admin. Usa aggiornamento diretto MongoDB.

---

## Parametri per tool

### MRIQC

| Parametro | Tipo | Default | Descrizione |
|-----------|------|---------|-------------|
| `participantLabel` | string | auto-detected | Etichetta soggetto BIDS (`sub-XXX` senza prefisso) |
| `nThreads` | int | `4` | Numero di thread |
| `memGb` | float | `8.0` | Memoria in GB |
| `noSub` | bool | `true` | Disabilita invio dati a MRIQC server |

### FreeSurfer

| Parametro | Tipo | Default | Descrizione |
|-----------|------|---------|-------------|
| `participantLabel` | string | auto-detected | Etichetta soggetto BIDS |
| `extraFlags` | string | `""` | Flag aggiuntivi per `recon-all` |
| `resumeIfExists` | bool | `false` | Riprende run incompleto |

### LST-AI

| Parametro | Tipo | Default | Descrizione |
|-----------|------|---------|-------------|
| `participantLabel` | string | auto-detected | Etichetta soggetto BIDS |
| `device` | string | `"cpu"` | Device PyTorch (`cpu`, `cuda`) |

---

## Struttura BIDS derivatives

I risultati vengono caricati nella struttura:

```
<derivatives_root>/
  <toolId>-<variante>/        # un dataset derivato per configurazione (parametri + versione del tool)
    dataset_description.json  # GeneratedBy con versione e parametri della variante
    logs/..._provenance.json  # provenienza del job (in .bidsignore)
    sub-<participantLabel>/
      <file output>
```

Identita' della variante: i parametri del manifest senza quelli `variant: false` (fasi, selezioni, esecuzione) e la
versione del tool, fissata al primo caricamento. Col solo nome di una variante esistente si riusano i suoi
parametri; per le fasi successive di recon-all (resume) indicare lo stesso nome. Ogni item derivato ha il campo
protetto `diademaProvenance` (solo id utente, mai nome o email).

La radice derivatives viene determinata risalendo la gerarchia delle cartelle finché non si trova un item `dataset_description.json`, poi cercando la sotto-cartella `derivatives`. Se non trovata, viene creata nella cartella padre dell'item.

MRIQC (worker push) segue il layout del comando locale: report HTML nella radice della pipeline, figure in
`sub-<label>/figures/` (solo se i derivati stanno nel dataset della sessione), `config-*.toml` e log in `logs/`,
tabelle di gruppo `group_*` nella radice (`POST /bids_hive/dataset/:folderId/run/mriqc-group`, worker con il
tool `mriqc-group` e manifest approvato). Storico dei job: `GET /bids_hive/folder/:folderId/jobs` (serve READ).

---

## Frontend

Il pannello UI viene iniettato automaticamente nella view di ogni item NIfTI (`.nii`, `.nii.gz`).

### Funzionalità

- **Run** – avvia il tool selezionato con i parametri del form
- **Cancel** – cancella il job in corso (visibile in stati `queued`/`running`)
- **Force Reset** – ripristina un job bloccato in `cancelling` (pulsante arancione)
- **Participant label preview** – banner verde che mostra il label rilevato automaticamente con la sorgente, aggiornato in tempo reale
- **Pre-fill** – il campo `Participant Label` viene pre-compilato con il valore rilevato all'apertura del form
- **Risultati** – link ai risultati dopo l'elaborazione

### Filtro item NIfTI

Il pannello è visibile solo su item NIfTI. Verifica a tre livelli:
1. Il nome file termina per `.nii` o `.nii.gz`
2. Il documento item contiene il campo `diadema`
3. Verifica asincrona tramite `GET /item/:id/files`

---

## Note implementative

Lo stato di sessione e item dei job lo scrive il server dagli eventi del job; lease e reaper rimettono in coda i job
di un worker che non risponde. `Cancel` su un job di una vecchia run Celery lo chiude subito.

---

## Sviluppo

```bash
# Installazione in modalità sviluppo
cd /workspace/bids_hive
pip install -e .

# Build frontend (dopo modifiche a web_client/)
cd girder_bids_hive/web_client
npm install && npm run build

# Avvio stack completo
cd /workspace
bash start-dev.sh
```

### Aggiungere un nuovo tool

Manifest in `hive-worker/hive_worker/manifests/`, immagine del worker, registrazione e approvazione nella pagina
admin: vedi `docs/aggiungere-un-worker.md`.

---

## Licenza

Apache-2.0 — vedi [LICENSE](../LICENSE)
