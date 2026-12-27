# Alfa della suite BIDS per Girder: piano di lavoro e verifiche (perimetro rivisto il 2026-12-23)

Questo documento riassume il piano operativo per arrivare alla prima alfa e dice, fase per fase,
cosa va verificato dal lato server (test automatici) e dal lato front end (interfaccia).
La versione di lavoro del piano, con tutti i riferimenti al codice, è un file locale non versionato.
Il quadro architetturale resta in `ARCHITECTURE.md`; le regole di sviluppo in `CLAUDE.md`.

---

## 1. Obiettivo dell'alfa

Il progetto è una **suite open source di plugin per Girder 5 per la gestione dei dati BIDS** (bids_import,
BIDS Hive, nifti_viewer, oauth2), con worker di calcolo descritti da manifest e un client Python (`girder_bids`).
Girder fa da aggregatore: i ricercatori caricano e trovano i dati, lanciano i tool sui server come da riga di
comando (frontend o Python) e riusano i risultati dei colleghi invece di rifare gli esperimenti.
DIADEMA è **un caso d'uso** (una configurazione di tool, worker e titoli), non il nome del progetto.

L'alfa è un sistema che, **su pochi dataset**:

- carica e valida dataset BIDS (`bids_import`, bids-validator);
- lancia MRIQC, FreeSurfer e LST-AI su sessione, soggetto e dataset, con risultati identici al lancio locale da
  CLI, su worker locali o remoti (anche scalabili) registrati dall'admin;
- registra la provenienza di ogni derivato (sorgente, tool, versione, parametri, job);
- permette di trovare sessioni e coorti per metadati non identificativi e risultati dei tool, ed esportarle.

**Perimetro rivisto il 2026-12-23** (il resto del documento va letto alla luce di questo):

| Tema | Decisione |
|---|---|
| Storage S3 (F2) | **Non indispensabile** per l'alfa: solo valutazione dei benefici. Il design non lo preclude (tutto l'I/O passa dall'API Girder, indipendente dall'assetstore); prima di dichiararlo, una prova dei flussi principali con un assetstore S3 |
| Migliaia di sessioni (F3.c, prove di carico) | **Dopo**: prima l'uso su pochi dataset, poi si scala. Il popolamento massivo va valutato più avanti |
| F3 | Ridotta: catalogo e coorti su piccola scala, lancio sulla coorte con il batch attuale (`_MAX_BATCH_TARGETS`) |
| Nomi | Testi visibili, README e documentazione parlano della suite; DIADEMA solo come esempio di configurazione. I nomi interni (`diadema.*`, campo `diadema`, handler `diadema_pull`, variabili `DIADEMA_*`) restano per compatibilità finché non si sceglie il nome della suite |
| Ordine | F1 (chiusura del calcolo) → F4 (provenienza) → F3 ridotta → nomi → Fine (documentazione, end-to-end su `deploy/testing` con pochi dataset, test dell'alfa con utenti) |
| Nome della suite (2026-12-24) | **NeuroGirder** (scelto dall'utente; PyPI e GitHub liberi; da verificare la policy dei marchi Kitware prima di pubblicare). I plugin mantengono i loro nomi |
| Viewer (2026-12-24) | **Dentro l'alfa**: etichette e LUT (#50), vista affiancata secondo giro (#54), QC e rassegna di coorte (#42, #43) |
| Rinviati | F2 (S3), batch e carico su migliaia di sessioni, popolamento massivo, app trame (sospesa dal 2026-12-22), caso AI (in sospeso) |

Scelte già prese:

| Tema | Decisione |
|---|---|
| Strategia | Incrementale su Girder: Girder resta il control plane (auth, ACL, catalogo, job); storage e calcolo diventano servizi separati |
| Ingestione | `bids_import` (staging, validazione, promozione) sull'assetstore di Girder; S3 rinviato (vedi sopra) |
| Calcolo | Job `girder_jobs` consegnati via HTTPS: Girder consegna ai worker della sua rete (push, F1.g), i worker remoti e scalabili chiedono il lavoro con il loro secret (pull, F1.i). Nessuna VPN; lo stesso worker gira in compose, su K8s (anche ScaledJob KEDA) o su un'altra macchina |
| Celery e RabbitMQ | **Restano**, ma solo per le code proprie di Girder 5 (`local`, `celery`) sul nodo Girder: cancellazione e copia di cartelle e import da assetstore girano lì |
| Output per la ricerca | Selezione coorti ed export; client Python `girder_bids` per lanciare, attendere, scaricare e caricare dataset |

## 2. Regole di esecuzione

- Ogni pacchetto segue lo stesso ciclo: `girder-test-engineer` scrive test di comportamento che
  **falliscono**; l'agente costruttore implementa finché passano; `code-reviewer` controlla il diff
  e i test. Solo dopo si committa, e solo su richiesta.
- Agenti in parallelo solo su file diversi. Su `rest.py` lavora un agente alla volta.
- `clinical-data-rules` vale sempre: solo dati sintetici nei test, nessun nome di file o paziente nei log.
- **Regola dall'audit:** nessuna correzione provvisoria per un difetto che un pacchetto successivo
  elimina comunque. Il codice che un pacchetto successivo si limita a *spostare* (logica dei task,
  parser NIfTI) si corregge subito.
- Test lato server, uno per plugin per invocazione:

  ```bash
  M="--mongo-uri=mongodb://mongodb:27017"
  docker compose exec girder pytest /workspace/bids_hive/plugin_tests/ -v $M
  docker compose exec girder pytest /workspace/bids_import/plugin_tests/ -v $M
  docker compose exec girder pytest /workspace/nifti_viewer/plugin_tests/ -v $M
  docker compose exec girder pytest /workspace/oauth2/plugin_tests/ -v $M
  ```

## 3. Stato dei pacchetti

| # | Pacchetto | Stato |
|---|---|---|
| F0.0 | Consumer della coda `local` di Girder 5 | Fatto e committato (`510f79e`) |
| P0 | Pulizia e debito tecnico | Eliminazioni classe A fatte (`069d5db`); restano le route item-level `derivatives_root`/`participant_label` |
| P0.s | Controlli di accesso su processing, derivatives_root, batch | Fatto (`bf8ca2f`) |
| F0.a | Propagazione di stato item ↔ sessione senza tag | Fatto (`5d257fe`) |
| C0 | Commit di `Dockerfile` e dei due `vite.config`, più la build sull'host di `diadema_pipeline` e `oauth2` | Committato (32eef68) |
| F0.d | Front end Girder: XSS, dicitura LST-AI, conteggio slice | Committato (3a88b0c). Seguito: `BatchLaunchDialog.js:94,376` senza escape, doppione `STATUS_LABELS` in `html.js` |
| S1 | Sicurezza del login Keycloak e OAuth | Committato (7284ccc). Aperti: bundle di CA in `deploy/full` per Keycloak; verificare che dietro nginx `getApiUrl()` dia https |
| F0.b | Igiene dei task (errori, upload, `ses-`, `keepSubjectsDir`) | Committato (e394e0a) |
| F0.c | `nifti_viewer`: log, `$set`, scope di `parseNifti` | Committato (8856363) |
| F1.a–F1.c | Job via HTTPS: handler `diadema_pull`, lease, reaper, token per job, worker | Committati (21a6890 e seguenti) |
| F1.g | Worker registrati per URL, consegna push | Committato |
| F1.h | Tool descritti da manifest; MRIQC (26.1.1, risultati identici al locale, `--notrack`, `mriqc-group`), bids-validator, tool solo da manifest con interfaccia web | Committati (c33b0e0, 7c9fc55, 99e3976, a1d5519) |
| F1.d FreeSurfer | recon-all sul worker a manifest | Committato (46678a6). Manifest v4 (e MRIQC v6) da approvare: le immagini non sono più sul dev e non si riscaricano senza permesso |
| F1.d LST-AI | Porting al worker a manifest | Fatto: manifest v3 con tutte le opzioni della CLI (5d72481), modelli HD-BET leggibili (6839be6), prova vera sul dev il 2026-12-25 |
| F1.i | Worker remoti e scalabili in modo pull (Docker su altra macchina, K8s ScaledJob KEDA), senza VPN | Fatto, provato su minikube |
| F1.f | Uscita dei tool da Celery (task, immagini e servizi dei worker, code `diadema_mriqc`/`freesurfer`/`lstai`, AMQPS e WireGuard) | Committato (2251ea2). Celery resta solo per le code `celery`/`local` di Girder |
| Client | `girder_bids` (1.0.0b1 dal 2026-12-25): comando `girder-bids`, tool con le opzioni del manifest, riaggancio, storico, download, upload, mount FUSE in sola lettura | Committato (0ad283e, f489c5f, f292357, 89bcfb4) |
| I4 | Validazione dei dataset all'import (bids-validator) | Committato (0f74138) |
| T0–T5 | App trame (shell + viewer trame-slicer) | **Sospesa** dal 2026-12-22 (T2a a metà nel working tree) |
| F2 | Storage S3 (MinIO) | **Rinviato**: solo valutazione dei benefici e prova di compatibilità |
| F3 ridotta | Catalogo e coorti su piccola scala, export, lancio sulla coorte col batch attuale, UI coorte | Committato: server (aa4d207), UI F3.d (30d0445). F3.c su migliaia di sessioni rinviata |
| F4 | Provenienza e osservabilità | Passo 1 committato (4055cd0, e253a36): provenienza, varianti, conferma di sostituzione, dry-run. Passo 2 da fare |
| QC v1 | Insiemi di revisione generici, export, `derivatives/qc`, blocco `qc` del manifest, insieme da una batch | Committato (e7afb8c, 9bbdb12, 1b52ce8); **alfa** e fermo per decisione dell'utente |
| Viewer #55 | Un solo viewer a 1-4 pannelli collegati | Passi 1-3 committati (7e21f0e, 797939a); passi 4-7 fatti e rivisti, manca la prova su GPU vera, poi commit. Passo 8 (QC) fermo |
| Stream C | Coorte, pannello sulle sessioni, selettore della radice, log di tutti i tool (#48) | Fatto e rivisto (2026-12-25), prova del ricercatore in corso, poi commit |
| Versioni | Beta dei componenti stabili | 2026-12-25: bids_hive, bids_import, hive-worker, client 1.0.0b1; nifti_viewer 1.1.0b1; QC alfa; oauth2 invariato |
| Guida | Guida utente e di installazione (MkDocs, `guide/`), validata da `guide-replicator` | Prima stesura e correzioni fatte; mancano gli screenshot e le parti in cambiamento |
| Repository pubblico | Repository nuovo, tutto su `main`, client nella stessa repo | Decisione del 2026-12-25; da preparare elenco per il PI, licenza, scansione segreti |
| Nomi | Testi visibili e documentazione sulla suite, DIADEMA come caso d'uso | Da fare |
| Fine | Documentazione, end-to-end su `deploy/testing` con pochi dataset, test dell'alfa con utenti (prove di carico rinviate) | Da fare |

---

## 4. Le fasi in dettaglio

### C0: correzioni non committate

- **Cosa:** il `Dockerfile` crea `/data/assetstore` di proprietà dell'utente `girder` (prima era
  di root e nessun upload funzionava su un clone pulito). I `vite.config` di `diadema_pipeline` e
  `nifti_viewer` risolvono `jquery`, `backbone` e `underscore` come `girder.$`, `girder.Backbone`,
  `girder._`: Girder 5 non li espone come globali, e il pannello DIADEMA andava in errore
  bloccando il viewer.
- **Server:** build da zero dell'immagine, suite dei tre plugin verde.
- **In più, dalla valutazione del front end:** `bash build-frontend.sh` non compila `diadema_pipeline`
  e `oauth2` sull'host: il loro `package.json` dipende da `file:../../../../girder/girder/web`, che
  esiste solo nell'immagine, e `npm install --silent` esce con codice 254 senza messaggi. Correzione
  verificata: togliere il blocco `dependencies` (sono moduli esterni per Vite), rigenerare i lockfile,
  `npm ci` senza `--silent` nel `Dockerfile`, `oauth2` nell'elenco dello script.
- **Front end:** vedi §5.1 (smoke di base).

### F0.d: front end Girder, correzioni piccole

- **XSS:** nomi di item e file, nome della radice del dataset e valori `diadema.*` sono inseriti
  nell'HTML senza escape (`DiademaPanel.js`, `BatchPanel.js`, `ResultsWidget.js`, `BatchMonitor.js`,
  `NiftiView.js`). Un utente con WRITE può far eseguire script a chi apre la sessione, admin
  compreso. Correzione: un solo `esc()` condiviso su ogni valore interpolato.
- **LST-AI:** numero e volume delle lesioni mostrati senza la dicitura "risultati di ricerca, non diagnosi".
- **Viewer:** il conteggio delle slice usa l'asse del file invece di quello anatomico
  (`dimsRAS`): sbagliato per volumi acquisiti in sagittale.
- **Front end:** §5.1 e §5.4.

### S1: Keycloak

- **Problema:** le chiamate a Keycloak hanno `"verify": False`, quindi chi sta in mezzo può
  fingersi Keycloak e rubare il client secret. In più `email_verified` non è controllato: il login
  viene collegato all'account Girder con la stessa email, e su un realm con registrazione libera
  basta registrarsi con l'email di un altro.
- **Correzione:** togliere `verify: False` (vale la CA di sistema o `REQUESTS_CA_BUNDLE`);
  rifiutare il login se `email_verified` non è vero.
- **Dalla valutazione del front end, nello stesso pacchetto:**
  - *open redirect*: `GET /oauth/provider?redirect=` accetta qualsiasi URL e al callback il server
    vi rimanda con `?girderToken=`. Un link mandato a chi ha già una sessione Keycloak consegna il
    suo token, anche da admin, a un sito esterno. Si accettano solo redirect relativi o della
    stessa origine, ricontrollati nel callback;
  - il token resta nell'URL e quindi nella cronologia e nei log di nginx: va tolto con
    `history.replaceState`.
- **Server:** `userinfo` finto con `email_verified` falso o assente → rifiuto e nessun account
  collegato; vero → login riuscito; nessuna richiesta con `verify=False`.
- **Deploy:** in `deploy/full` la CA che firma il certificato di Keycloak deve essere nel bundle
  del container Girder, altrimenti il login si rompe.
- **Front end:** §5.2.

### F0.b: igiene dei task DIADEMA

- `bids_upload_derivative` propaga l'errore (prima ritornava `None` e il job chiudeva
  "completed" senza derivati).
- Percorso dei derivati `derivatives/<tool>/sub-X/ses-Y/<datatype>/`: due sessioni dello stesso
  soggetto non si cancellano più a vicenda.
- In `diadema.<tool>.error` solo tipo d'errore ed exit code; stderr e log di `recon-all` solo
  nel log del job.
- `keepSubjectsDir=False` di default (route, dispatch e task).
- **Rimandati:** cartella temporanea per job → F1.c/F1.d (`ctx.tmpdir`); niente sovrascritture → F4.
- **Server:** `plugin_tests/test_task_hygiene.py` (rimosso con F1.f insieme ai task Celery).
- **Front end:** §5.3.

### F0.c: `nifti_viewer`

- Nessun nome di item, file o sidecar né query di ricerca nei log; solo ID Girder.
- Il parse scrive solo il campo `nifti` con `$set`: non cancella più un `diadema.*` scritto in
  parallelo da un worker.
- `POST /item/:id/parseNifti` richiede `DATA_WRITE` (prima bastava un token di sola lettura).
- **Rimandati a F1.e:** parse fuori dal processo Girder, whitelist del sidecar.
- **Whitelist del sidecar (I0, 2026-12-23):** fatta. `nifti_viewer.SIDECAR_FIELDS` (solo parametri di
  acquisizione) vale per `parseNifti` e per l'ingest all'upload, che ora salva anch'esso sotto
  `nifti.meta.json_metadata` invece di fondere il sidecar in `meta`; la ricerca non usa più `Institution*`,
  `DeviceSerialNumber`, `StationName`. Gli item già ingeriti si puliscono una volta per ambiente (idempotente):
  `docker compose exec girder girder shell /workspace/nifti_viewer/scripts/scrub_sidecars.py`.
  Rischio residuo: `ProtocolName` e `SeriesDescription` sono testo libero scritto alla console e restano
  (metadati e ricerca); sono comunque già leggibili da chi ha READ sull'item tramite il file JSON. Da
  rivalutare con la de-identificazione dell'uploader BIDS.
- **Ingest fuori dal processo Girder (F1.e, 2026-12-23):** l'upload accoda `nifti_ingest` (solo l'ID del
  file) sulla coda `local`, servita dal worker accanto a Girder (`girder-worker` in dev, `celery-worker` in
  testing/full; il task è registrato con l'entry point `girder_worker_plugins` di nifti_viewer), senza
  Job Girder né token utente (`girder_job_disable`). Scritture atomiche: `$set` di `nifti.meta` e `$push`
  su `nifti.files` solo se l'id del file manca (niente voci perse fra ingest concorrenti, niente doppioni
  a ripeterlo). Broker giù: l'upload riesce, il parse si rifà con
  `parseNifti`. `parseNifti` resta sincrono (azione esplicita dell'utente su un item).
- **Server:** sezione F0.c di `nifti_viewer_test.py`.
- **Front end:** §5.4.

### F1: job via HTTPS (opzione B), costruita su `girder_jobs`

Principio: cambia solo **consegna e cancellazione**. Stato, progresso, log e fine passano già da
`PUT /job/:id` con il job token.

| Pacchetto | Contenuto |
|---|---|
| F1.a | Handler `diadema_pull`: `scheduleJob` porta a QUEUED; `POST /diadema_pipeline/job/claim` (API key del worker) prende il QUEUED più vecchio compatibile con le capacità del worker; lease rinnovato a ogni `PUT /job/:id`; reaper che rimette in coda (max 3 tentativi) o chiude in ERROR, via `jobs.status.validTransitions`; job token creato al claim e revocato a fine job e al requeue; `GET /diadema_pipeline/job/stats` per KEDA |
| F1.b | Worker `diadema-worker`: loop claim → esecuzione → `PUT /job/:id`; backoff con jitter; `--max-tasks`/`--max-idle`; si ferma se il job risulta CANCELED o il token è revocato (401) |
| F1.c | Task spostati nel pacchetto del worker (niente import del server Girder), `run(ctx, params)`; migrazione MRIQC; dispatch su `diadema_pull`; cancel/reset/cleanup con `Job().cancelJob`/`updateJob`, mai update forzati; `forceJobCancelled` solo su job DIADEMA; endpoint risultati che accetta solo il job token del job registrato (chiude i risultati falsi e l'upload tardivo); cartella per job da `ctx.tmpdir`, rimossa anche su errore, e via `output_base_dir` e i volumi di output; ogni eccezione del `run()` (anche etichette BIDS e download, oggi fuori dal `try` dei task) porta lo stato DIADEMA a `error` |
| F1.d | FreeSurfer (upload assorbito nello stesso `run()`, JSON statistiche con nome fisso), poi LST-AI |
| F1.e | `nifti_ingest` come task Celery sulla coda `local`; l'handler di upload fa solo `.delay()`; sidecar salvato solo per i campi della whitelist; ricerca senza `Institution*`, `DeviceSerialNumber`, `StationName` |
| F1.f | Uscita dei tool DIADEMA da Celery: via `worker_entry.py`, le code `diadema_mriqc`/`freesurfer`/`lstai`, AMQPS 5671 e l'utente RabbitMQ remoto; KEDA su `metrics-api`. Prima vanno ridichiarati heartbeat, prefetch e `acks_late` per il worker `celery,local` |
| F1.g | Worker definiti dall'admin per URL (rete Docker, Kubernetes, altro), consegna push da Girder, un job alla volta per worker, log completi salvati (vedi sotto) |
| F1.h | Tool descritti da un manifest YAML nel worker (parametri, comando, risultati, widget), approvato dall'admin; MRIQC per primo (vedi sotto) |
| F1.i | Worker remoti in modo pull (solo HTTPS in uscita), scalabili con KEDA, senza VPN (vedi sotto) |

**Note dalla revisione pre-commit di F0.b/F0.c (2026-12-12), da chiudere nei pacchetti che toccano quel codice:**
- **F1.c/F1.d:** i `logger.info` di `bids_upload_derivative` scrivono ancora il nome BIDS del derivato (Sovrascrittura, Nuovo item, Upload completato) → loggare `target_item_id`/`dtype_id`; i progress "Avvio recon-all/LST-AI: {cmd}" (`freesurfer.py:610`, `lstai.py:229`) e il contenuto della cartella di output (`mriqc.py:374`) mandano nei messaggi del job percorsi temporanei ed etichette `sub-`/`ses-` → nel job solo un messaggio generico, il comando nel logger.
- **F1.c:** `resolveSessionParticipantLabel` e `getSessionFiles` (`rest.py:1314`, `:1373`) chiamano `bids_resolve_session_label`, che ora non inghiotte gli errori: con READ sulla cartella ma non sulla padre (cartella non `ses-*`) rispondono 500 invece di `session_label: null` → try/except che restituisce None in quei due handler.
- **F1.e:** ~~read-modify-write sul campo `nifti` nell'handler async~~ fatto (`$set` + `$addToSet` in
  `nifti_ingest`). Resta da valutare `updated` nel `$set`.
- **F1.b/F1.c (da F1.a):** nel claim la scrittura di `diademaTokens` non è condizionata: un `cancelJob` nei millisecondi tra le due scritture lascia il token dati vivo fino a 24 h (rileggere lo stato dopo e revocare se non RUNNING); un cancel durante il reaper revoca anche il job token (il worker riceve 401 invece di status 5: gestirlo come cancellazione); `cleanupStuckJobs` forza ERROR su Mongo e va sostituito dal reaper prima che i job pull usino gli stessi tipi.
- **F1.c (da F1.b):** il worker sceglie il task da `kwargs["tool_id"]`: il server deve metterlo nei kwargs dei job `diadema_pull`. Job token di 24 h (`TOKEN_DAYS=1`): un job più lungo perde il token a metà. Il heartbeat rimanda gli ultimi `progress*` con `notify=false` (un PUT vuoto non rinnova il lease); un valore di progresso vecchio può essere rimandato per un istante e un PUT bloccato può arrivare dopo la fine (riceve 401, innocuo). Il 401 viene gestito come annullamento.

Test lato server di F1: claim concorrente (vince uno solo), lease scaduto che torna in coda,
tentativi esauriti, token revocato al requeue e a fine job, cancellazione vista dal worker, 403
senza API key, worker ucciso che non resta "running", risultati rifiutati senza job token.

Front end: §5.5.

#### F1.g: worker definiti dall'admin per URL, consegna push (decisione del 2026-12-23)

Decisione: un worker è **un URL dove è ospitato** (rete Docker, Kubernetes, altra macchina), con i tool
che sa eseguire. Al Run è **Girder a chiamare il worker** (push), non più il worker a chiedere
lavoro (claim). Supera la consegna di F1.a/F1.b; resta tutto il resto: job `girder_jobs`, job token
e token dati per job, progresso e stato con `PUT /job/:id`, lease, reaper, stato DIADEMA guidato dal job.
Prova E2E del modello pull (2026-12-23, MRIQC su template MNI152): successo in 6 min, errore gestito.

- **Definizione (setting `diadema.workers`, pagina admin DIADEMA):** elenco di
  `{name, url, tools, enabled, secret}`. Esempi di URL: `http://diadema-mriqc-worker:8000` (rete
  Docker), `http://mriqc.diadema.svc:8000` (Service Kubernetes nello stesso cluster),
  `https://worker.ente.example` (cluster remoto, anche via WireGuard). Validazione: schema
  http/https, tool esistenti, nomi unici. `secret` generato dal server, mostrato per copiarlo
  nell'ambiente del worker (`WORKER_SECRET`); Girder lo manda in un header a ogni chiamata.
  Pulsante "Test" che chiama `GET {url}/health` dal server e mostra versione e stato (libero/occupato).
- **Consegna:** al Run il job resta QUEUED; il dispatcher sceglie un worker abilitato con il tool e
  fa `POST {url}/jobs` con id, kwargs, job token e token dati. 202: job RUNNING con lease. 409
  (occupato, **un job alla volta per worker**) o errore di rete: worker successivo; nessuno libero:
  resta QUEUED. Il dispatcher gira a ogni Run, a ogni fine job e ogni 15 s (anche reaper).
- **URL di ritorno:** il worker sa da sé come raggiungere Girder (`GIRDER_API_URL` nel suo ambiente:
  `http://girder:8080/api/v1` in Docker, l'URL pubblico https altrove); Girder non lo manda.
- **Annullamento:** nessuna chiamata al worker. Il worker lo vede già dal `PUT`/`GET /job` (stato
  CANCELED, oppure 401 per i token revocati) e ferma il tool.
- **Log, tutti salvati:** il worker manda nel log del job una riga per fase e l'output completo del
  tool (stdout e stderr, a blocchi). Per non superare i 16 MB del documento Mongo, nel job resta la
  coda (ultime ~2000 righe) e il log intero viene caricato come file nella cartella dei derivati della
  sessione (`logs/<tool>-<jobId>.log`). L'output contiene etichette `sub-`/`ses-` e percorsi
  temporanei: lo vedono solo il proprietario del job e gli admin, che hanno già accesso ai dati.
- **Pagina dei job:** titolo `DIADEMA MRI QC – sub-xx / ses-yy`, link alla sessione nei metadati
  del job, worker che l'ha eseguito.
- **Worker (`diadema-worker/`):** il loop di claim diventa un piccolo server HTTP (libreria standard,
  un job alla volta) con `GET /health` e `POST /jobs`, entrambi col secret; i task `run(ctx, params)`
  non cambiano.
- **Deploy:** Docker, servizio nella rete dello stack; Kubernetes, Deployment + Service (o Ingress per
  un cluster remoto).
- **Scaling in base alle risorse (soprattutto per i batch), da valutare in tre livelli:**
  1. *Requisiti per tool:* ogni tool dichiara CPU, RAM e GPU che gli servono (es. MRIQC 4 CPU/8 GB,
     FreeSurfer 1–4 CPU/8 GB, LST-AI GPU). In Kubernetes diventano `requests`/`limits` del pod, così
     lo scheduler mette i pod solo su nodi con risorse libere; in Docker, limiti del container.
  2. *Capacità del worker:* `/health` riporta risorse totali e libere; il worker accetta un job solo
     se il tool ci sta, quindi "un job alla volta" diventa il caso minimo e una macchina grande
     esegue più job leggeri insieme. Il dispatcher sceglie il worker con più margine.
  3. *Pool che scala:* un URL può essere un pool (Service Kubernetes davanti a un Deployment): KEDA
     scala le repliche dalla coda per tool (`GET /job/stats`, che resta) fino a un massimo deciso
     dall'admin, e il cluster autoscaler aggiunge nodi se servono. Scale-to-zero possibile: con
     repliche a 0 il job resta QUEUED finché `/health` non risponde. In Docker niente autoscaling:
     repliche fisse.
  Da decidere: precedenza fra un batch grande e i Run singoli (oggi il primo arrivato), per esempio
  turni per utente o per batch, così un batch di 200 sessioni non blocca gli altri.
- **Tolti:** `POST /job/claim`, gruppo `remote-workers`, API key dei worker, `WORKER_CAPS`
  (`GET /job/stats` ora solo admin, finché KEDA non avrà una credenziale dedicata).
- **Stato (2026-12-23): base fatta, non committata.** Setting e sezione Workers nella pagina admin
  (con "Test"), dispatcher con `/health` prima della consegna, titolo e link del job, worker HTTP,
  log completi (nel corpo dei PUT, a blocchi da 64 000 caratteri, senza codici ANSI; file
  `logs/<tool>-<job>.log` tra i derivati), `http` solo verso host interni, compose e `CLAUDE.md`.
  E2E sullo stack dev: errore con la causa nel log, secondo job in coda partito alla fine del primo,
  successo su template MNI152. Residui minori della revisione: worker spenti rallentano il giro
  (timeout di 2 s ciascuno, serve un backoff); `is_private` accetta anche loopback e link-local;
  `logs` non è un datatype BIDS; il log del job può perdere l'inizio (il file intero resta).
  Da fare: livelli 1–3 dello scaling, `ARCHITECTURE.md`, credenziale dedicata per `job/stats`.
- **Test:** dispatch al worker libero, 409 che passa al successivo, nessun worker libero (resta in
  coda e parte alla fine di un altro job), worker irraggiungibile, secret sbagliato rifiutato dal
  worker, log intero caricato anche su errore, setting non valido rifiutato.

#### F1.h: tool descritti da manifest YAML (decisione del 2026-12-23)

Obiettivo: aggiungere un tool (o un worker) con un file YAML, senza toccare `rest.py`, il JavaScript del
plugin o `_TOOL_CONFIG`.

- **Dove sta:** `diadema-worker/diadema_worker/manifests/<tool>.yaml`, nell'immagine del worker; il
  worker lo espone con `GET /manifest` (stesso secret di `/health`).
- **Approvazione:** il pulsante Test della sezione Workers mostra la versione offerta e quella approvata;
  Approve fa rileggere il manifest a Girder (lato server, mai dal browser), lo valida e lo salva in
  `diadema.tool_manifests`. Una versione nuova resta inattiva finché non la si approva: il job porta
  `manifest_version` e il worker rifiuta una versione diversa dalla sua.
- **Schema chiuso** (`girder_diadema_pipeline/manifest.py`): chiavi sconosciute rifiutate, niente regex,
  niente HTML nei testi, segnaposto del comando limitati a `input_dir`, `output_dir`, `work_dir`,
  `participant`, `session`; glob dei risultati relative e senza `..`. Parametri: solo quelli che il server
  sa usare (`modality`, `timeout`). Widget: `metrics`, `files`.
- **Worker:** `runner.py` esegue il manifest (`runner: generic`); `runner: python` torna al task Python
  (`mriqc.py`, intatto). La suite MRIQC gira su entrambi i runner (parità).
- **Girder:** `GET diadema_pipeline/tools` dà a ogni utente autenticato il manifest senza comando; il
  lancio MRIQC usa modalità e limiti del timeout del manifest approvato; senza manifest, le regole fisse.
- **Interfaccia:** il form di lancio (sessione e batch) e il widget dei risultati del viewer nascono dal
  manifest; senza, le definizioni statiche (`views/tools/*.js`) e la vista scritta a mano. Il widget
  `files` porta alla pagina Girder del derivato (report HTML mai aperti dentro Girder).
- **Report e BIDS (2026-12-23):** il report HTML incorpora le figure (data URI, solo file della cartella di
  output: `diadema_worker/report.py`), altrimenti scaricato da Girder resta senza immagini. Layout
  BIDS-Derivatives: `derivatives/<tool>/dataset_description.json` (`DatasetType: derivative`, `GeneratedBy`) e
  `.bidsignore` (`logs/`, `*.html`) creati ai risultati se mancano; report alla radice della pipeline; log in
  `derivatives/<tool>/logs/sub-<pl>_ses-<sl>_<tool>-<job>.log`; ogni derivato comincia con `sub-<pl>_ses-<sl>_`;
  gli input portano il nome BIDS originale (`stem`, entità `acq-`/`run-`/`task-` conservate); senza
  `dataset_description.json` fra gli antenati il lancio parte con un avviso.
- **Figure del report e dati clinici:** i mosaici di MRIQC possono mostrare il volto. Le figure si incorporano
  solo se i derivati stanno nel dataset BIDS della sessione (chi li legge vede già le immagini sorgente:
  `embed_report_figures` nei kwargs); con radice esplicita o collection il report resta senza figure. Report
  oltre 90 MiB con le figure: si carica senza (limite dei derivati 100 MiB).
- **Approvazione:** il Test mostra comando e impronta; Approve rimanda l'impronta vista e riceve 409 se il
  manifest è cambiato nel frattempo.
- **Migrazione:** le sessioni elaborate prima di F1.h hanno il report in `sub-*/ses-*/<datatype>/` e i log in
  `sub-*/ses-*/logs/`; un nuovo lancio scrive nel layout nuovo e i vecchi file restano (da pulire a mano).
  Un worker con immagine precedente carica il log come `<tool>-<job>.log`: rifiutato (400), il job non fallisce.
- **Stato (2026-12-23):** MRIQC fatto. E2E: approvazione dalla pagina admin, MRIQC su
  sub-mni SUCCESS col runner generico, form e widget verificati nel browser. Test: plugin 386 + 2 skip,
  worker 98, JS 15.
- **Da fare:** parametri passati al comando (`flag`), input `one` (file scelto), widget `summary`,
  `table`, `overlay` (Niivue), parser Python registrati (statistiche FreeSurfer), FreeSurfer e LST-AI
  sul manifest, revoca di un'approvazione dalla pagina admin, rimozione del codice statico dopo la
  validazione.

**Aggiornamento F1.f (2026-12-24):** le note di questo documento che parlano di ripiego Celery (profilo
`celery-mriqc`, `deploy/k8s-remote-worker`, tool che "restano su Celery") sono storiche: task, immagini e manifest K8s
Celery sono stati tolti. FreeSurfer e LST-AI si lanciano solo col manifest approvato; `worker_entry.py` resta per il
solo worker `celery,local` (heartbeat, prefetch, `acks_late`, `copy_events`).

**Fedeltà MRIQC al comando locale (2026-12-23):**
- Il worker push MRIQC di sviluppo è su 26.1.1 (`hive-worker/mriqc.Dockerfile`, utente non root `mriqc`), e dallo
  stesso worker anche `deploy/testing` e `deploy/full` (servizio `diadema-pull-worker`, da registrare nella pagina
  admin). Il worker Celery 25.1.0.dev45 resta nel profilo compose `celery-mriqc` come ripiego (li' `random_seed`
  non esiste). `deploy/k8s-remote-worker` usa ancora quel task Celery: con MRIQC in push non riceve job.
- `--notrack` e' fisso in tutti i comandi MRIQC (manifest, fallback python, task Celery).
- Risultati identici al locale solo con la stessa versione e `--random-seed` fissato: senza, MRIQC non è
  deterministico.
- `mriqc-group` legge solo `derivatives/mriqc` nella radice del dataset e solo gli IQM della 26.
- **Storico** (`GET bids_hive/folder/:folderId/jobs`): chi ha READ sulla cartella vede login e parametri dei job
  lanciati da altri sulle cartelle che può leggere (mai token, log o percorsi del server).
- **Non fatto:** versione minima dello strumento nel manifest (es. `min_version: 26.1.0`). Il worker al Test
  riporta impronta e versione del manifest, non quella di MRIQC: servirebbero la versione in `/health`, la
  chiave nello schema e il confronto in `testWorker`/`approveManifest`. Oggi un manifest v3 su un'immagine
  25.1 si approva, e il run fallisce solo se si usa `random_seed`.

**FreeSurfer sul manifest (2026-12-23):** `hive_worker/manifests/freesurfer.yaml` (`cli: recon-all`), immagine
`freesurfer-worker/Dockerfile.push`, servizio `freesurfer-hive-worker` (profilo compose `freesurfer`). Passa al
push solo col manifest approvato, altrimenti resta su Celery.
- Argomenti a flag appesi al comando: chiave `flag` (boolean, enum, numeri; `optional` = omesso), enum `as_flag`
  (es. `directive: -all`), tipo `flags` (lista da `allowed`; lista JSON o stringa JSON). `extraFlags` libero non
  esiste sul push (400). I parametri storici della route (`openmpThreads`, `noIsrunning`, `keepSubjectsDir`,
  `fsTimeout`, `hemi=both`) sono ricondotti a quelli del manifest.
- Input `mode: roles`. Senza indicazioni: un solo T1w (il primo per nome, mai con entita' `ce-`), il T2w se
  c'e' (`-T2 -T2pial`), FLAIR mai. Con `t1wFileId`/`t2wFileId`/`flairFileId` (liste separate da virgole, fino a
  `max`: `t1wFileId` accetta piu' T1w, un `-i` ciascuno) o `selectedFileIds` decide l'utente; un FLAIR esplicito
  sostituisce il T2 automatico, T2 e FLAIR insieme danno 400, un file indicato e non usabile da' 400.
- Risultati `results.tree`: la cartella del soggetto in `derivatives/freesurfer/sub-<pl>_ses-<sl>/` (albero
  SUBJECTS_DIR, `.bidsignore` con `sub-*/`), tetto `max_mb` (oltre: solo stats e log, la cartella resta sul
  worker solo con `keep_subject_dir`), riassunto `freesurfer_stats` (stats come il task, piu' `metrics` per il
  widget). Dopo `-all`/`-autorecon3` senza statistiche il job va in errore (`require_summary`).
- Un run completo (non di ripresa) riuscito toglie dalla cartella del soggetto i soli file caricati da run
  precedenti dello stesso tool e della stessa sessione (marcati `diademaTree`) e non ricaricati, dove il
  proprietario ha ancora WRITE. I file aggiunti a mano (es. `brainmask.edit`, label) restano; il log del job
  ne riporta il numero. Se il run fallisce, o se l'albero supera il tetto, i file vecchi restano.
  Limite: un file a mano con lo stesso nome e percorso di un file di FreeSurfer viene sovrascritto e marcato
  (poi un run che non lo produce lo toglie); le modifiche manuali vanno salvate con nomi propri. Due sessioni
  con le stesse etichette sotto la stessa radice dei derivati si sovrascrivono i file omonimi.
- Segreti: ogni sottoprocesso del worker parte senza `WORKER_SECRET`, `GIRDER_*` e variabili con
  SECRET/TOKEN/KEY/PASSWORD nel nome; `scripts/*.env` non si carica.
- Sul push `extraFlags` non vuoto da' 400 (`subjectsDir` e `outputBaseDir` dal 2026-12-24 sono ignorati); `keepSubjectsDir` diventa
  `keep_subject_dir` (cartella tenuta sul worker, non piu' un percorso condiviso).
- Fasi successive: `keep_subject_dir` tiene la cartella nel volume del worker (per sessione Girder); le
  direttive in `inputs.resume` la riusano senza `-i`. Vale solo sullo stesso worker. Scadenza:
  `FREESURFER_KEEP_DAYS` (default 2, sotto 1 vale 1) dall'ultimo uso, controllata all'avvio e prima di ogni job
  (mai la sessione del job che parte).

**Nota di rilascio (chiave `cli` e FreeSurfer):** nell'ordine (1) aggiornare Girder (`bids_hive`) e riavviarlo;
(2) aggiornare e riavviare i worker; (3) nella pagina admin, Workers: Test e Approve di ogni manifest
(MRIQC compreso: `cli` ne cambia l'impronta). Girder vecchio rifiuta le chiavi nuove, per questo va per primo.
Fra il passo 2 e il 3 i job MRIQC in coda restano in coda (il dispatcher non consegna a un worker con
un'impronta diversa dall'approvata) e partono dopo l'approvazione. Un job gia' consegnato e in esecuzione al
riavvio del worker si interrompe: alla scadenza della lease torna in coda (fino a 3 tentativi). Far finire i job
in corso prima del passo 2.
- Da fare: E2E con l'immagine vera; verifica dei flag con `recon-all --help`.

#### F1.i: worker remoti che chiedono il lavoro (decisione del 2026-12-23)

Worker generici e scalabili (Docker su qualunque macchina, Kubernetes) senza VPN: accanto alla consegna
push di F1.g, un worker con `mode: pull` chiama Girder in HTTPS e non apre porte.

- **Setting** `diadema.workers`: `mode` `push` (default) | `pull`. In pull l'URL e' scartato; il secret
  identifica il worker (unico fra i pull), si rigenera dalla pagina admin.
- **Route** (secret in `X-Diadema-Worker-Secret`, confronto a tempo costante, altrimenti 401):
  `POST /bids_hive/workers/claim` `{version, tools, manifests: {tool: manifest}}` → payload della consegna
  push o `{"job": null}`; `GET /bids_hive/workers/queue` → `{"queued": n}`. Il claim riusa le regole del
  dispatcher (`_claim_for` → `claim_job`): tool assegnati e dichiarati, impronta del manifest approvato.
- **Manifest**: il worker pull li manda interi (Girder non puo' chiamarlo per leggerli) e il server ne calcola
  le impronte; l'ultimo contatto (collection `diadema_worker_contact`) serve a Approve e alla pagina admin.
- **Worker**: `WORKER_MODE=pull`, backoff 2-30 s con jitter, `WORKER_MAX_JOBS`, `WORKER_MAX_IDLE`; `http` solo
  verso host interni.
- **Deploy**: `deploy/remote-worker/` (Compose push e pull, ScaledJob KEDA `metrics-api`, Deployment,
  NetworkPolicy); guida `docs/aggiungere-un-worker.md`. `deploy/k8s-remote-worker` rimosso con F1.f.
- **Solo job token** (push e pull, revisione di sicurezza): nessun token del proprietario esce da Girder. I file
  si leggono con `GET /bids_hive/job/:id/file/:fileId` (sessione: solo gli id scelti dal server nei kwargs;
  bersaglio: il sottoalbero) e `GET .../files?folderId=` (una cartella del bersaglio), solo a job RUNNING e con
  READ del proprietario ricontrollato. `POST .../release`: il worker fermato da SIGTERM restituisce il job (le
  prime 3 volte senza consumare un tentativo). Girder e worker vanno aggiornati insieme.
- **Revoca immediata** dei job RUNNING di un worker pull rimosso, disattivato o con secret rigenerato.
- **Coda** (`workers/queue`): conta solo tool dichiarati nell'ultimo contatto e con manifest approvato uguale;
  senza contatto conta i tool assegnati.
- **Limiti accettati:** niente rate limit sulle route; con KEDA il primo contatto di un tool da
  approvare va fatto con un pod avviato a mano.
- Verificato sul dev: worker pull MRIQC senza porte, dati sintetici, job SUCCESS e derivati caricati, coda 1 → 0,
  uscita con `WORKER_MAX_JOBS=1` e `WORKER_MAX_IDLE`.
- Da fare: prova su un cluster vero con KEDA (manifest mai applicati) e attraverso nginx/TLS.

#### F1.d LST-AI sul worker a manifest: studio (2026-12-23)

**Com'e' oggi (Celery, `tasks/lstai.py`, `lst-worker/Dockerfile`).** Solo lettura del codice: l'immagine
`jqmcginnis/lst-ai:v1.2.0` non e' presente in locale. Il task lancia `lst_ai --t1 T1 --output DIR --threshold X
[--flair F] [--no-gpu]`, tollera la FLAIR mancante, cerca un `report.json` e carica tutta la cartella in
`derivatives/lstai/sub-/ses-/anat` con i nomi del tool. Secondo la documentazione di LST-AI (da verificare
sull'immagine) la CLI e' `lst`, la FLAIR e' obbligatoria, la GPU si sceglie con `--device` e non esiste
`report.json`: oggi conteggio e volume resterebbero vuoti e `--no-gpu` farebbe fallire il comando.

**Tool.** Input T1w + FLAIR nativi (LST-AI fa da se' registrazione, skull stripping con HD-BET e annotazione;
`--stripped` se gia' fatto). Output nello spazio FLAIR: maschera binaria, maschera annotata (1 periventricolare,
2 iuxtacorticale, 3 sottocorticale, 4 infratentoriale), CSV di numero e volume. Risorse indicative, non misurate:
minuti su GPU, anche ore su CPU, 16 GB di RAM. Modelli da includere nell'immagine; nessuna telemetria nota.

**Decisioni.**
- Tool id `lstai` invariato (route, stato, batch, impostazioni, widget) e cartella `derivatives/lstai/`: BIDS non
  impone il nome della cartella di pipeline, e rinominarla dividerebbe i derivati gia' scritti.
- Manifest `mode: roles` come FreeSurfer (`t1w` e `flair` con `min: 1, max: 1`, T1w automatico mai `ce-`): il
  400 senza FLAIR arriva da `_role_inputs` senza codice nuovo.
- Lo schema aveva solo `results.tree` (nomi non BIDS, ignorati) e `per_input`: aggiunto `results.files` (percorso
  esatto del file prodotto -> nome BIDS, `labels` per le dseg, parser registrato).
- Parametri come da CLI, tipi chiusi (verificati il 2026-12-25 su `lst --help` e sul sorgente dell'immagine,
  manifest v3): `threshold`, `device` (cpu|0), `fast_mode`, `stripped`, `threads`, `lesion_threshold` (mm³),
  `segment_only`, `probability_map` (quattro `*_probseg` caricati da `--temp`, ora nella cartella del soggetto),
  `clipping_min`/`clipping_max` (i due valori di `--clipping`, sempre passati), `timeout`. Esclusi:
  `--existing_seg`/`--annotate_only` (manca un ruolo maschera: i ruoli prendono solo modalita' grezze).
  `useGpu` della route non si usa sul push: decide `device`.
- Riassunto dai CSV (`lstai_results.py`): colonne inattese, o un volume diverso da Num_Vox x voxel della maschera
  (unita' non mm3), = job in errore prima di caricare, mai numeri inventati.
- Rilancio: Girder toglie da `sub-X/ses-Y/` i derivati di run precedenti della stessa sessione non riprodotti
  (solo quelli marcati `diademaTree`, mai file fatti a mano).
- Disclaimer "research result, not a diagnosis" in descrizione del tool, titolo del widget, `results.message` e
  sidecar delle maschere.

**Layout BIDS-Derivatives** (`derivatives/lstai/`, `dataset_description.json` e `.bidsignore` scritti da Girder),
sotto `sub-X/ses-Y/anat/`, prefisso `sub-X_ses-Y_`:
`space-FLAIR_label-lesion_mask.nii.gz` e `.json` (`SpatialReference`: URI `bids:raw:` della FLAIR sorgente,
`Sources`: T1w e FLAIR; `orig` senza `Sources` se i nomi in ingresso non sono BIDS o i derivati stanno fuori dal dataset);
`space-FLAIR_desc-annotated_dseg.nii.gz`, `.json`, `.tsv` (index, name);
`space-FLAIR_label-lesion_stats.tsv`, `space-FLAIR_desc-annotated_stats.tsv` (non sono suffissi BIDS:
`*_stats.tsv` in `.bidsignore`).
`raw` e' definito in `DatasetLinks` di `dataset_description.json` come percorso relativo `../..` (per tutti i tool
i cui derivati stanno nel dataset sorgente; un `raw` gia' scritto non si cambia). Provenienza: `results.source_item_ids`, versione, soglia.

**Stato.** Manifest, runner, schema, parser, widget, `lst-worker/Dockerfile.push` e servizio compose
`lstai-hive-worker` (profilo `lstai`) fatti, con test su un finto `lst`. Lo switch al push avviene col manifest
approvato; senza, il task Celery resta come ripiego.
**Da fare:** build dell'immagine; `lst --help`; output e CSV veri contro manifest e parser; prova senza rete;
E2E.

#### Nome: BIDS Hive (2026-12-23)

`diadema_pipeline` si chiama **BIDS Hive** (`bids_hive`, worker `hive-worker`); DIADEMA ne è una
configurazione. Rinominato solo il livello visibile (cartelle, pacchetti, entry point, nome mostrato, route
REST, bundle web, Dockerfile, deploy). Restano col nome vecchio: nomi Celery dei task, code, campo `diadema`,
setting `diadema.*`, handler `diadema_pull`, variabili `DIADEMA_*`, nomi dei servizi Docker; `/diadema_pipeline`
resta come alias di `/bids_hive`. In questo documento i riferimenti precedenti alla data restano col nome
vecchio. Da fare negli ambienti: ricostruire le immagini (contengono il pacchetto `girder-diadema-pipeline`;
gli entrypoint lo disinstallano) e, per i worker remoti Kubernetes, ricostruire le immagini prima di applicare
gli YAML aggiornati (`--include=girder_bids_hive.tasks`); aggiornare Girder prima dei worker push (il nuovo
`hive-worker` chiama `/bids_hive`, che un Girder precedente non ha).

#### Uploader BIDS: plugin `bids_import` (decisioni del 2026-12-23)

Analisi di partenza: rapporto dell'agente girder-architect del 2026-12-23 (staging, promozione, worker di validazione).
Decisioni dell'utente:
- **Alfa:** solo dataset BIDS già pronti (cartella o file da browser, girder-client per i grandi); niente DICOM→BIDS.
- **Zip:** per ora no.
- **Validazione:** bids-validator (v2) nel worker; gli errori sono un **avviso**, non bloccano la promozione.
  L'utente può anche **saltare la validazione**.
- **Defacing:** opzionale (strumento da scegliere: pydeface o mri_deface).
- **Chi carica:** chiunque abbia WRITE sulla destinazione; nessun gruppo dedicato.
- **Forma:** **plugin installabile a parte** (`bids_import`), non un modulo di `diadema_pipeline`. Per non
  importarne le parti interne, `diadema_pipeline` deve offrire un'interfaccia pubblica e piccola per i job su
  worker con un bersaglio diverso dalla sessione (es. `register_target(kind, ...)` chiamato nel `load()` del
  plugin `bids_import`).
- **Validatore (I4, deciso il 2026-12-23):** scarica il dataset intero, escluso `derivatives/` (`exclude` nel manifest).
- **Prerequisito:** F1.e (`nifti_ingest`): oggi il sidecar JSON è copiato intero nei metadati dell'item e
  campi come `InstitutionName`, `DeviceSerialNumber`, `StationName` finiscono su Mongo e nella ricerca
  (`nifti_viewer/girder_nifti_viewer/__init__.py:340-361`, `:432-442`). Whitelist prima di dati reali.

Pacchetti: I0 = F1.e; I1 staging e promozione (plugin `bids_import`, solo server); I2 pannello di upload con
anteprima sub/ses/datatype; I3 bersaglio generico dei job in `diadema_pipeline` (interfaccia pubblica); I4
manifest `inputs.mode: dataset`, report di validazione, worker `bids-import`; I5 avvisi e scelta "salta
validazione"; I6 defacing opzionale. Post-alfa: DICOM→BIDS, zip.

**I3a (2026-12-23):** `bids_hive/girder_bids_hive/targets.py`, unica interfaccia che un altro plugin importa:
`register_target(kind, tools, check, max_bytes, level)` nel proprio `load()`, poi `launch`/`cancel` dalle proprie
route (bids_hive non ha una route di lancio generica). Il job è un `diadema_pull` senza `sessionFolderId`, con
`diademaTarget` e nei kwargs solo `{tool_id, timeout, target: {kind, folder_id, size}}` (niente lista di file:
il worker percorre la cartella con il token dati); lo stato sta in `folder.diadema.<tool>` del bersaglio, lo
scrive l'handler `bids_hive_target` con la stessa traduzione delle sessioni (`update_folder_from_job`, estratta
da `sync_diadema_from_job`), nessun item toccato. La dimensione si calcola sul sottoalbero (`folder.size` di
Girder conta solo gli item diretti). Manifest: `inputs.mode: dataset` (+ `exclude`), segnaposto solo
`input_dir/output_dir/work_dir`, `results.dataset: {report, summary}`. Decisioni dell'utente: report completo in
`derivatives/bids-validator/` del dataset, riassunto in `diadema.<tool>.results`; la validazione richiede solo
WRITE sullo staging (non `diadema.launch_users`). Test: `plugin_tests/test_targets.py`.
Dopo la revisione: un manifest dataset è rifiutato per i tool di sessione (`_TOOL_CONFIG`) e `register_target`
non li accetta; stato e job_id scritti insieme dopo il claim; il rilascio su errore tocca solo il proprio claim.
Limiti: con `force` il job precedente non viene annullato (gira fino alla fine, i suoi update sono ignorati, come
per le sessioni); la dimensione confrontata con `max_bytes` comprende anche `derivatives/`.
**I3c (2026-12-23):** risultati dei job sui bersagli, con il job token come per le sessioni.
`POST /bids_hive/job/:jobId/target/file?name=&dir=reports|logs` (corpo grezzo) scrive in
`<bersaglio>/derivatives/<tool>/<dir>/<name>` (stesso nome = file sostituito solo a upload riuscito);
`POST /bids_hive/job/:jobId/target/results` (`{results}`, max 256 KB, niente chiavi `$`/`.`) porta la cartella a
`completed` e crea `dataset_description.json` (DatasetType derivative, Name = titolo del manifest) e `.bidsignore`
(`logs/`, `reports/`). Guardia: job RUNNING col proprio job token, cartella non rilanciata, WRITE del proprietario
ricontrollato. In `rest.py` estratti, senza cambiarli, `_running_pull_job`, `_body_size`, `_store_body`; il token
di un job su bersaglio resta respinto (409) dalle route di sessione. I derivati stanno dentro lo staging e
viaggiano con la promozione. Tool id `bids-validator`: la cartella è `derivatives/<tool id>`. Limite (come per le
sessioni): se il job fallisce dopo aver caricato i log, `derivatives/<tool>/` resta senza
`dataset_description.json` finché un job non manda i risultati; il validatore v2 non entra in `derivatives/`
senza `--recursive`, quindi non lo segnala.
**I4 (2026-12-23):** validazione dell'intero dataset con bids-validator 3.1.1 (pip `bids-validator-deno`), primo
manifest `inputs.mode: dataset` (`exclude: [derivatives]`, `exit_codes: [0, 16]`: 16 = errori trovati, il job
riesce). Worker `bids-validator-worker/` (non root, `WORKER_TOOLS=bids-validator`: l'immagine offre solo i tool
che sa eseguire), registrato e approvato dall'admin come gli altri. `bids_import` registra il bersaglio
`bids_import.dataset` (staging o dataset indicizzato) e espone `POST dataset/:id/validate` e `/validate/cancel`
(WRITE), `GET dataset/:id/validation` (READ); senza BIDS Hive 501. Il runner scarica il sottoalbero con i nomi
dei file (nomi non sicuri, link, duplicati e conflitti file/cartella saltati), si ferma se annullato, carica il
report in `derivatives/bids-validator/reports/` e manda un riassunto (validità, conteggi per codice, primi 50
problemi, versione); un report oltre il limite di upload non perde il riassunto (`report_uploaded: false`). UI:
"Validate" nella finestra di upload (mai bloccante) e sezione "Validation" nella scheda del dataset. Corretto
anche: un manifest già normalizzato ora si rivalida (approvare un secondo tool falliva). Limiti: tetto fisso di
200 GiB e controllo del disco contati anche sui derivati; un `dataset_description.json` già presente nel derivato
non viene aggiornato con la versione nuova.
**Tool di sessione solo da manifest (2026-12-23):** un manifest approvato con `inputs.mode: all_matching` si
lancia da sessione e batch anche fuori da `_TOOL_CONFIG` (configurazione derivata: `job_type bids_hive.<tool>`,
titolo del manifest, pull, caps = tool id; `_TOOL_CONFIG` ha la precedenza, FreeSurfer e LST-AI restano su Celery).
Parametri generici nel manifest: `enum` (parole senza `-` iniziale), `integer`/`float` (min e max obbligatori),
`boolean`; `default` obbligatorio, niente stringhe libere; nel comando solo `{nome}` o `--opt={nome}` (numeri con
`min < 0` solo nella seconda forma), mai in `version_command` o nei glob; nomi riservati per route e segnaposto.
Valori in `kwargs.params`, ricontrollati dal worker (tipo, enum, limiti; float senza notazione scientifica).
`GET /tools` riporta `level: session|dataset`. Cancel e reset accettano anche un tool con stato registrato su una
cartella `ses-XX` (manifest revocato con job in coda). Client Python `girder-bids-client/` (`girder_bids`) sopra
girder_client. Il web client mostra anche i tool che hanno solo il manifest (boolean come checkbox, widget di
display per tutti i tool); la nota "da fare" precedente è superata (verifica del 2026-12-24).

**I1 fatto (2026-12-23):** plugin `bids_import/` (entry point `bids_import`, solo server).
- `POST /bids_import/staging` (`name`, `destinationType`, `destinationId`): cartella privata in
  `BIDS staging/` dell'utente, WRITE sulla destinazione e nome libero controllati subito.
- `GET /bids_import/staging/:id/check` (WRITE sullo staging): controllo dei soli nomi (`check.py`, puro);
  ogni problema è un avviso con codice e percorso.
- `POST /bids_import/staging/:id/promote` (ADMIN sullo staging): WRITE e nome ricontrollati; ogni `X.json`
  entra nell'item del suo `X.nii[.gz]`; cartella spostata e rinominata nella destinazione con l'ACL della
  destinazione su tutto il sottoalbero; `data.process` sui NIfTI raggruppati, così `nifti_ingest` legge il
  sidecar filtrato. Gli avvisi tornano nella risposta, non bloccano.
- Dopo la revisione: risposte filtrate (niente ACL), dimensioni corrette dopo il raggruppamento, 403 se il
  sottoalbero contiene cartelle che chi promuove non amministra, promozione interrotta ripetibile, staging
  privato anche se la radice "BIDS staging" è condivisa. Il download di una cartella da Girder mette i file
  di un item con più file sotto il nome dell'item: per un layout BIDS (I4) i percorsi si ricostruiscono dai
  nomi dei file.
- **D1 fatto (2026-12-23):** indice dei dataset su Mongo. `dataset_description.json` filtrato
  (`description.py`, campi e tipi chiusi) nel campo `bids` della cartella radice, esposto a READ; aggiornato
  all'upload del file (`data.process`; i derivati scritti da BIDS Hive solo se `bids_import` è installato nella
  stessa istanza Girder), a cancellazione, rinomina e spostamento della descrizione (eventi `model.item.*` e
  `model.file.remove`), alla promozione e con `POST /bids_import/dataset/:id/index`; la ricerca esclude gli
  staging non promossi (`includeStaging`). Una copia di cartella non porta l'indice: si rifà con `/index`. `GET /bids_import/dataset/:id` e `GET /bids_import/datasets`
  (filtri `datasetType`, `name`, `bidsVersion`, `generatedBy`, paginazione, permessi Girder): interrogabile
  da girder_client. Alla promozione `bidsImport` salva anche soggetti, sessioni e file.
- **D5 fatto (2026-12-23):** `participants.tsv` (+ `participants.json`) in `bids.participants` come soli
  aggregati (`participants.py`, puro): mai righe né ID, testo libero e codici numerici solo contati, mai
  minimo e massimo, quartili arrotondati con >= 10 valori, TSV senza quoting, BOM tolto, limite 1 MB;
  filtri `minParticipants` e `hasColumn`. **Soglia delle celle piccole disattivata** (`K = 1`, conteggi
  esatti, decisione dell'utente: chi legge l'indice legge anche il file); il meccanismo (`other`, accorpamento
  con un solo valore nascosto, `missing` solo accanto a conteggi visibili) resta testato con K=5. **Da
  riattivare (K=5) prima di qualsiasi catalogo aperto a chi non ha READ sul dataset.**
- **D2 fatto (2026-12-23):** web client di `bids_import` (vite, `views/card.js` puro con `node --test`): scheda
  del dataset sopra la cartella radice indicizzata (tipo, versione BIDS, metadati, link solo http(s)/DOI,
  pipeline, partecipanti come barre e mediana/IQR, "Re-read files" con WRITE); `bids_import` in Dockerfile,
  `build-frontend.sh` ed entrypoint di testing/full.
- **D3 fatto (2026-12-23):** nella scheda del dataset raw l'elenco dei derivati indicizzati in `derivatives/`
  (nome, pipeline e versione, link alla cartella); nella scheda di un derivato in `<raw>/derivatives/<x>` il
  link "Derived from" al dataset di origine. Solo client, con `GET folder` (filtrato per permessi, espone
  `bids`); limiti: solo le prime 100 cartelle di `derivatives/` (segnalato nella scheda), nessun uso di
  `SourceDatasets`, nessun link per derivati annidati (`derivatives/<x>/sourcedata/...`) né elenco dei
  `derivatives/` dentro un derivato.
- **D4 fatto (2026-12-23):** README e CHANGES (anche `.md`, `.txt`, `.rst`) della radice del dataset nella
  scheda, come testo semplice con escape (niente markdown: nessun HTML del file nella pagina), README aperto e
  CHANGES chiuso; sopra 256 KB, o se l'item ha più file, solo il link al download. Solo client (`GET item`,
  `item/:id/files`, `file/:id/download`). Limiti noti: testo decodificato come UTF-8, CHANGES scaricato anche
  se chiuso, README e README.md mostrati entrambi.
- **I2 fatto (2026-12-23):** upload dal browser. Pulsante "BIDS" (e voce nel menu azioni) nelle cartelle e
  collection con WRITE, non dentro un dataset già indicizzato (sì in `derivatives/`). Finestra: scelta della
  cartella (`webkitdirectory`), anteprima pura in `views/upload.js` (soggetti, sessioni, tipi di dato, file,
  dimensione; file di sistema e cartelle nascoste esclusi, `.bidsignore` tenuto), nome modificabile, upload
  nello staging (I1) con `FileModel.upload` di Girder (non `uploadToFolder`: riassegna `file.name`, in sola
  lettura su un `File`), avanzamento, Stop e Retry dal file non riuscito, avvisi del controllo del server in
  chiaro (non bloccano), "Publish dataset" = promozione e apertura del dataset. Provato end-to-end sul dev
  (sidecar raggruppato, ingest con il solo `EchoTime`). Dopo la revisione: chiudere la finestra ferma
  l'upload; Stop sblocca anche un upload appeso (FileModel non emette errori su risposte non JSON, es. 502);
  pulsante nascosto in tutto un dataset indicizzato (antenati dal breadcrumb).
- **Ripresa dell'upload (I2, 2026-12-23):** Retry riprende il file interrotto dal byte già ricevuto
  (`resumeUpload` di Girder; l'id dell'upload si registra intercettando `FileModel._uploadChunk`, perché con
  un 502 Girder non salva `resumeInfo`); i file già nello staging con stesso nome e dimensione si saltano
  (niente doppioni se si perde solo la risposta dell'ultimo chunk); riscegliendo la stessa cartella la
  finestra propone di continuare lo staging non pubblicato dello stesso dataset e destinazione (finestra
  chiusa, login dopo un 401, altro computer). Provato sul dev: Retry da 20 MB su 60, 53 file su 151 saltati
  alla ripresa, nessun doppione. Limiti: niente drag and drop di cartelle, upload un file alla volta; un 401
  a metà upload apre il login di Girder al posto della finestra (si riapre e si riprende); un file interrotto
  chiudendo la finestra lascia un upload parziale che solo un admin elimina (`system/uploads`) e alla
  ripresa riparte da capo; il server vuole chunk di almeno 5 MB (`core.upload_minimum_chunk_size`).
  Dopo la revisione: niente ripresa mentre il chunk fermato è ancora in volo (il server sta scrivendo e
  l'offset cadrebbe a metà: file corrotto) ma upload nuovo del file, con il rischio di un item "nome (1)"
  se la richiesta vecchia poi si chiude; un file si salta solo se l'item è più recente della modifica
  locale (sidecar corretto a pari lunghezza); Upload attende la ricerca dello staging da riprendere.
  Altri limiti: due finestre sullo stesso staging caricano doppioni; riprendendo uno staging, nome e
  permessi alla destinazione si ricontrollano solo alla pubblicazione; con l'orologio del server indietro
  rispetto al client un file appena salvato non si salta e resta un doppione "nome (1)".
- Limiti: `.bidsignore` non applicato; controllo sincrono sull'intero albero (da spostare se i dataset
  diventano molto grandi); nessuna lista degli staging né annullamento dedicato (si usa la cartella).

### Traccia T: app trame, repository di dati medici su Girder (in parallelo con F1)

Decisione del 2026-12-12, confermata dopo lo spike: l'app trame è **un repository di dati medici,
partendo dalle immagini, basato su Girder**, e diventa il front end principale. Il viewer è una sua
funzione, non il prodotto.

- **Girder resta la fonte di verità:** collection, cartelle, item, file, metadati e permessi sono
  quelli di Girder. L'app non ha un modello di dati suo e non controlla i permessi al posto di
  Girder: nasconde i comandi non permessi, ma decide sempre il server.
- **Due componenti**, perché in trame-slicer la scena è una per processo:
  - *shell* leggera e condivisa (repository, ricerca, account, job), senza Slicer né VTK;
  - *viewer* trame-slicer, un processo per utente avviato quando si apre un volume e chiuso alla
    fine o per inattività, circa 0,6–1,1 GB ciascuno.
- **Dentro l'alfa:** navigazione, ricerca su metadati Girder e campi BIDS (soggetto, sessione,
  modalità; niente testo libero), metadati, download, upload solo NIfTI, utenti, gruppi e
  permessi, visualizzazione, lancio e stato dei job. Login e creazione degli utenti restano a
  Keycloak e al plugin oauth2.
- **Fuori dall'alfa:** DICOM; amministrazione di assetstore, plugin e impostazioni del server, che
  restano nel web client Girder classico.
- **Dove:** cartella `trame-app/`, pacchetto Python separato (`main.py`, `core.py`, `ui/`,
  `engine/`, `data/`). Parla con Girder solo via HTTPS, con il token dell'utente; mai una API key
  di servizio. Il codice dello spike è la base del viewer.
- **Job:** la shell usa le route REST di `diadema_pipeline` che già esistono, senza ripeterne la
  validazione. Parte dopo F1.c.
- **Dati clinici:** cache per sessione utente, limitata, cancellata alla chiusura, con file
  nominati per ID Girder; solo ID nei log; metadati di acquisizione filtrati; metriche e mappe di
  lesione etichettate "risultati di ricerca, non diagnosi"; upload come nuovi item, mai
  sovrascrittura.
- **Geometria:** overlay su griglia diversa mostrato allineato nello spazio fisico con l'avviso
  "griglia diversa"; rifiutato se le due immagini non si sovrappongono nello spazio.

**Esito dello spike T0 (2026-12-12): GO per trame-slicer 2.1.1.** Su dati sintetici e una sola
macchina: orientamento corretto (200/200 voxel T1, 300/300 aseg); circa 69 ms dalla rotella al
frame su CPU e GPU; caricamento T1+aseg+lesioni 8,2 s su CPU e 1,8 s su GPU; 3D 640 ms su CPU e
55 ms su GPU. Condizioni e lacune trovate dallo spike e dalla revisione:
- la tabella colori FreeSurfer non è in slicer-core: si monta dall'installazione FreeSurfer del
  worker (non nel repo, per la licenza);
- i `.mgz` non si aprono: conversione in NIfTI quando l'app scarica i dati;
- opacità degli overlay applicata al quadrato (0,4 diventa 0,16);
- test di orientamento solo sul caso facile (mancano voxel anisotropi, qform/sform, LPS); test
  esclusi dall'immagine Docker; errore poco chiaro con file mancante;
- dicitura "non diagnosi" mancante; etichette fuori dalla tabella colori in grigio senza avviso;
- runtime nvidia di Docker non installato sull'host: per la GPU serve nvidia-container-toolkit.

| Pacchetto | Contenuto |
|---|---|
| T0 | Spike trame-slicer. **Fatto, GO** |
| TS | **Fatto (2026-12-12): scelto `girder_client` + Vuetify.** Spike del layer dati: `trame-gwc` (widget Girder di Kitware, compatibilità con Girder 5 non dichiarata) contro `girder_client` + Vuetify, provati sullo stack dev: login, browser, ricerca, upload |
| T1 | Repository: login, navigazione con riconoscimento BIDS, ricerca, scheda item con metadati filtrati, download con cache, utenti, gruppi e permessi |
| T2 | Viewer avviato dalla shell: MPR T1w/FLAIR, `aseg` con colori FreeSurfer e legenda, maschera LST-AI, controllo di griglia, conversione `.mgz`, tabelle MRIQC e FreeSurfer, report MRIQC, carico lesionale; prima le correzioni della revisione |
| T3 | Upload NIfTI e organizzazione (cartelle, metadati), confronto affiancato di due sessioni, provenienza (F4) se presente |
| T4 | Job: lancio per sessione e batch, stato, annullamento, reset tramite le route esistenti (dopo F1.c) |
| T5 | Deploy: shell e launcher dei viewer negli stack, in `deploy/full` dietro nginx con TLS e Keycloak, tetto di viewer per RAM, GPU se presente |

**Esito dello spike TS (2026-12-12): B, `girder_client` lato server + Vuetify 3 nostri.** `trame-gwc` 0.2.1 funziona con Girder 5 ma: richiede `trame<4` (il viewer è su trame 4), CORS da aprire, token nel browser in un cookie non HttpOnly, nessuna cache server, non torna al login con token scaduto, rimette il token nel fragment dopo OAuth (contro S1). Punto critico per la shell condivisa: **lo stato di trame è condiviso tra tutti i client del processo** (fuga provata): dati utente solo in `state.client_only` o come ritorno dei trigger, identità per client con un `sid` casuale per login mappato a un `GirderClient` per sessione lato server (il token non esce dal processo); test di integrazione a due utenti obbligatorio in T1. Girder tratta un token revocato o scaduto come anonimo (200 vuoto, non 401): controllare `me()` prima di elencare. `resource/search` non cerca nei metadati: ricerca BIDS da `DiademaCatalog` (F3) o filtro sui nomi `sub-`/`ses-` per l'alfa. Prototipo in `trame-app/spikes/ts/` (`b/girder_repo.py`: eccezioni, pagine, repo e cache; sessioni per `sid` in `a/app_b.py`); in T1 diventa `data/` con moduli errors, models, repo, sessions, cache e un adattatore verso trame.

**Limiti noti di T1 (2026-12-13):** le chiamate `girder_client` non hanno timeout (Girder fermo blocca la richiesta); il download passa tutto in memoria sul server; la scheda Account cambia solo il livello di voci ACL già presenti, senza aggiungerne o toglierne, e mostra al massimo 50 gruppi senza paginazione; un solo processo della shell per `cache_root`; la scheda Account non è stata provata nel browser; il test dello stato condiviso legge attributi privati di trame (`conftest.snapshot_stato`).

Decisioni per T2 (2026-12-13): dopo lo spike T2-0 (`trame-app/spikes/t2/`, NiiVue contro VolView)
il viewer è **VolView 4.6 nel browser**, in un iframe della shell: nessun processo né memoria per
utente sul server. I file arrivano da **URL monouso** serviti dalla shell (segreto casuale, scadenza
breve, una sola lettura); il token Girder non arriva mai al browser. `aseg` va convertita sul server
in `.seg.nrrd` con nomi e colori FreeSurfer; avvisi (etichette fuori tabella, "griglia diversa",
"risultati di ricerca, non diagnosi") nella shell sopra l'iframe. qform≠sform: VolView/ITK può
scegliere la qform (20 mm di scarto nello spike), quindi il server controlla l'intestazione con
nibabel prima dell'invio. La decisione precedente (processo trame-slicer per utente in nuova
scheda, tetto `--max-viewers`) è superata. T2 diviso in T2a (VolView servito dalla shell,
URL monouso, scelta dei file della sessione, conversione `aseg` → `.seg.nrrd`, controllo di griglia e
di qform/sform, avvisi) e T2b (tabelle MRIQC e
FreeSurfer, report MRIQC, carico lesionale). F1.c diviso in F1.c1 (lato server) e F1.c2 (task MRIQC
nel worker). Prima di T3: se servono scritture specifiche DIADEMA, per esempio un giudizio
di QC per derivato, che richiederebbero un endpoint nuovo in `diadema_pipeline`.

Test lato server della traccia: layer dati con un Girder finto (ACL, 401, cache, ricerca, upload
rifiutati) e motore del viewer con NIfTI sintetici dalla geometria non banale.

#### F1.j PoC: Celery come regista sul nodo Girder (decisione del 2026-12-24, dopo l'alfa)

Perche': Girder 5 (e girder_worker, ora dentro Girder) usa Celery con un broker raggiungibile dai worker; noi
abbiamo tolto il broker dal percorso dei worker (F1.g/F1.i). Verifica delle fonti (2026-12-24): nessun precedente
Kitware di worker solo HTTP; worker esterni riconosciuti (girder#3857, `GIRDER_WORKER_API_URL` da girder#3874) ma
sempre sul broker; cumulus/HPCCloud (fermi dal 2020/2022) tenevano Celery solo lato Girder. La PoC prova a
riprendere Celery dove porta benefici senza perdere i nostri.

Da non perdere: B1 worker solo HTTPS in uscita (niente VPN ne' broker esposto); B2 solo token del job; B3 stato
solo nel job Girder; B4 solo comandi da manifest approvato; B5 KEDA sulla coda HTTP e worker registrati per URL.

Varianti: **A** (scelta) task Celery di consegna sul nodo Girder, worker invariati, pull fuori da Celery: tiene
B1-B5. **B** girder_worker remoto col broker: perde B1 (AMQPS esposto), B2 (`girder_client_token` piu' ampio del
job), B3 (stato del risultato Celery, toppe di `worker_entry.py`). **C** broker per sito federato con quello di
Girder: il broker di Girder resta esposto, perde B1 in parte e B2.

Variante A:
1. Lancio come oggi (job QUEUED) piu' `dispatch_job.apply_async(job_id)` sulla coda `hive_dispatch`, consumata
   solo sul nodo Girder (non `local`).
2. `dispatch_job`: worker push libero e compatibile, `POST {url}/jobs`; 409 -> `self.retry` con backoff;
   priorita' dai messaggi RabbitMQ (`x-max-priority`); `acks_late`.
3. Presa del job atomica su Mongo (`find_one_and_update`) condivisa col claim pull: niente doppioni con messaggi
   ripetuti, piu' dispatcher o un claim concorrente. Serve comunque, anche senza Celery.
4. Reaper come task periodico (Celery beat) al posto del thread.
5. Via il thread di consegna e `DIADEMA_DISPATCHER=0`: consegna ridondata. Flower sulle consegne; le ore di
   calcolo restano nel job Girder.
Non risolve l'equita' tra utenti: serve comunque un tetto di job in corso per utente.

Passi (2-3 giorni): P1 presa atomica unica in `pull_jobs.py` con test di concorrenza; P2 `dispatch_job` e reaper
periodico (entry point `girder_worker_plugins` minimo per due task, F1.f lo toglie per i tool); P3 interruttore
thread/Celery in configurazione (rollback immediato); P4 servizio `hive-dispatch` nel compose di sviluppo, due
repliche, coda con priorita'; P5 misure; P6 rapporto e decisione (adottare, tenere il thread, o solo P1).

Criteri: (1) due dispatcher, uno ucciso a meta' di 100 job con worker finti: nessun job perso ne' consegnato due
volte; (2) worker occupato (409) servito appena libero; (3) un job ad alta priorita' esce prima dei normali in coda;
(4) suite di sicurezza dei worker invariata, nessun broker ne' token oltre a quello del job; (5) costo: righe
aggiunte contro quelle tolte, latenza di consegna, un servizio in piu' in `deploy/testing` e `deploy/full`. Se vince
solo (1), basta P1 con piu' thread di consegna senza Celery.

### F2: storage S3 (MinIO)

- MinIO negli stack dev e testing; assetstore S3 nativo di Girder creato da
  `bootstrap_girder.py` se c'è `GIRDER_S3_BUCKET`; credenziali solo da variabili d'ambiente.
- Upload diretto al bucket con URL prefirmati; i worker scaricano sempre passando dall'API Girder.
- Import di bucket esistenti come `importDataTask` sulla coda `local`, con hook che accoda
  `nifti_ingest`; endpoint admin `POST /item/nifti_reindex?folderId=`.
- Da verificare: `consumer_timeout` di RabbitMQ per import molto grandi.
- Front end: §5.6.

### F3: catalogo, coorti, batch su larga scala

- **F3.a** `DiademaCatalog`: una riga per immagine con riferimenti, entità BIDS, campi di
  acquisizione **non identificativi** in whitelist, metriche chiave dei tool e stato per tool.
- **F3.b** `GET /diadema_pipeline/cohort` (filtri su whitelist, paginazione, ACL efficiente),
  export CSV/TSV in streaming, coorti salvate con snapshot degli id.
- **F3.c** Batch su `diadema_batch_target` con `insert_many` di job `diadema_pull`; tetto a migliaia
  di sessioni; stato batch come aggregazione paginata.
- **F3.d** UI: pannello coorte (filtri, conteggio, export, lancio batch). Le metriche LST-AI sono
  etichettate come risultati di ricerca, **non diagnosi**.
- Front end: §5.7.

#### F3 ridotta: decisioni (2026-12-23)

Lato server in `girder_bids_hive/cohort.py`; UI (F3.d) dopo.

- **Nessun `DiademaCatalog`: query al volo.** Per decine o centinaia di sessioni bastano una query di
  cartelle per livello e una di item. Niente da sincronizzare con eventi, e le ACL sono sempre quelle
  correnti (filtro nella query, `findWithPermissions`). Oltre 20.000 immagini la richiesta è rifiutata:
  lì, o quando la latenza pesa, si passa al catalogo (F3.a).
- **Una riga per immagine NIfTI**, con `sessionFolderId` per il batch. Radici: `rootId`, oppure tutte le
  cartelle leggibili con `dataset_description.json` (esclusi `derivatives`, `sourcedata`, `code` e gli
  staging non promossi). L'indice di `bids_import` non serve: ha solo aggregati dei partecipanti.
- **Whitelist**: da `participants.tsv` solo `age` (90 = 90 o più), `sex`, `group`, `handedness`, solo
  valori di forma chiusa e solo con READ sulla radice del dataset. Nessun nome di file o di item.
  Metriche: alcuni IQM MRIQC (per immagine) e numero e volume delle lesioni LST-AI (per sessione,
  ripetuti su ogni immagine), colonne `lstai_research_*`: risultati di ricerca, non diagnosi.
- **Route** (sotto `/bids_hive`): `GET cohort`, `GET cohort/export` (CSV o TSV in streaming),
  `POST|GET cohort/saved`, `DELETE cohort/saved/:id`. La coorte salvata conserva filtri e id; si
  riapre con `cohortId`, che ricontrolla gli accessi.
- **Batch**: nessuna route nuova; la UI raccoglie i `sessionFolderId` e chiama `/batch/run/:toolId`
  (tetto `_MAX_BATCH_TARGETS`). F3.c rimandata.

### F4: provenienza e osservabilità

- Ogni derivato riporta sorgente con checksum, tool e versione, parametri, `job_id`, data.
  Nessuna sovrascrittura (chiude `overwrite=True`).
- Idempotenza per `job_id` nell'endpoint risultati.
- `GET /diadema_pipeline/stats` per i conteggi.
- Front end: §5.8.


#### F4: decisioni (2026-12-24, con il parere dell'agente ricercatore)

- **Provenienza** su ogni derivato, in un campo protetto dell'item (`diademaProvenance`, scritto solo dal server,
  leggibile con READ) e in un file dentro `derivatives/` (sopravvive al download, in `.bidsignore`): utente che ha
  lanciato (solo id, mai nome o email; negli export solo se richiesto), worker, inizio, fine e caricamento,
  tool e versione reale, manifest (versione, digest), `job_id`, parametri chiesti ed effettivi, variante,
  file sorgente con id e sha512, `replaces: <job_id>` se sostituisce.
- **Varianti** come dataset derivati distinti `derivatives/<tool>-<variante>/` (convenzione BIDS
  `<pipeline>-<variant>`), ognuno col suo `dataset_description.json` (GeneratedBy con versione e parametri che
  definiscono la variante). Il confronto e' con la configurazione dichiarata dalla cartella, non con la sessione.
  Identita' = comando effettivo senza i parametri `variant: false` + versione del tool (non il digest del
  manifest: un `hint` corretto non crea varianti).
- **Parametri `variant: false`** nel manifest: fasi e selezioni (`directive`, `modality`, `no_isrunning`,
  `verbose_reports`, `-debug`) ed esecuzione (`timeout`, `nprocs`, `omp_nthreads`, `openmp`, `parallel`,
  `threads`, `mem_gb`, `keep_subject_dir`), registrati nella provenienza. Contano tutti gli altri, compresi
  `random_seed` e `device` di LST-AI.
- **Nome della variante** scelto dall'utente (anche al primo run), alfanumerico; vuoto = impronta dei parametri.
  Nome gia' usato con parametri diversi: 400 con i parametri che differiscono e chi ha creato la variante.
  Versione del tool cambiata: rifiuto con richiesta di un nome nuovo (mai una variante silenziosa). Con il solo
  nome si rilancia con i parametri della variante.
- **Rilancio sulla stessa configurazione con risultati gia' presenti:** il server non sostituisce in silenzio:
  risponde indicando che i risultati ci sono (sessioni, job, data) e chiede conferma esplicita (`replace`); con
  conferma il file viene sostituito e la provenienza registra `replaces`. Avviso se nella sessione ci sono file
  non caricati dall'ultimo job (es. edit manuali di FreeSurfer). Supera la riga di §5.8 "il derivato precedente
  resta disponibile".
- **Dry-run** del lancio: dove va (cartella, variante), quante sessioni sostituisce.
- **Difetto da chiudere per primo:** `_update_generator_version` riscrive la versione nel
  `dataset_description.json` esistente, cosi' i vecchi output risultano prodotti dalla versione nuova.
- **Stato del primo passo (2026-12-24): fatto.** Scelte dove la specifica non bastava: `modality` e `timeout` non
  contano mai; booleani falsi e liste vuote non entrano nell'identita'; per i `flags` la chiave e' `variant_false`
  (`-parallel`, `-debug`); la versione del tool si controlla al primo caricamento (server) e prima del calcolo (worker);
  la variante resta prenotata sulla sua cartella anche se il primo job fallisce; `derivatives/<tool>/` precedenti
  intatti e senza confronto; nel batch le sessioni con risultati si saltano senza `replace`.
  Da segnalare: limiti di CPU/memoria applicati dal worker non sono nei parametri effettivi.
- **Primo passo:** correzione di GeneratedBy, provenienza, varianti su disco, nome e rifiuto con spiegazione,
  conferma della sostituzione, dry-run, variante nel client (`run`/`download_derivatives(..., variant=)`), in
  `mriqc-group` e nell'export della coorte (colonna `variant`). **Secondo passo:** stato per variante nel pannello,
  rinomina e cancellazione della variante (intera, con conferma), avviso su input diversi fra sessioni (es. T2 per
  `-T2pial`) con colonna nell'export, idempotenza dei risultati per `job_id`, `GET /bids_hive/stats`.

### Fine

- `ARCHITECTURE.md` e `CLAUDE.md` riscritti per l'opzione B (incluso il chiarimento su quando i
  test richiedono la reinstallazione del plugin).
- Carico con dati sintetici (NIfTI 8×8×8, N = 10.000): tempo di ingestione, latenza coorte ed
  export, batch da 5.000 sessioni con worker finti.
- End-to-end reale: MRIQC e FreeSurfer su testing con MinIO, poi lo stesso worker come K8s Job
  remoto che raggiunge solo la 443; un worker ucciso a metà deve far tornare il job in coda.

---

## 5. Test lato front end

Oggi nel repo non ci sono test automatici del front end (nessuna dipendenza Playwright). La
proposta è:

- **subito:** la checklist manuale qui sotto, da eseguire alla chiusura di ogni pacchetto,
  con la console del browser aperta (nessun errore JS è il primo criterio);
- **da F3.d:** uno smoke test Playwright (skill `girder-web-client`) che copra §5.1 e il lancio di
  una sessione con worker finto, da eseguire in CI contro lo stack dev.

Prerequisiti: stack dev su `:8080`, `bash build-frontend.sh` dopo ogni modifica JS, un utente
admin e un utente normale, una collection con un dataset BIDS **sintetico**
(`sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz`, `sub-01/ses-02/...`, sidecar JSON).

### 5.1 Smoke di base (ogni pacchetto)

- [ ] La home e il login si caricano senza errori in console.
- [ ] I bundle dei tre plugin si caricano: nella scheda Network nessun 404 su
      `static/built/plugins/...`.
- [ ] Aprendo un item NIfTI compaiono il viewer e il pannello DIADEMA, e nessuno dei due blocca
      l'altro (regressione del bug `jQuery`/`Backbone` corretto in C0).
- [ ] Pagine di configurazione: `#plugins/diadema_pipeline/config` e `#plugins/oauth/config` si
      aprono e salvano.
- [ ] Upload di un file nuovo: va a buon fine (regressione dell'assetstore di root, C0).
- [ ] `bash build-frontend.sh` su un clone pulito, **sull'host**, compila tutti e tre i plugin,
      `oauth2` compreso; se fallisce, l'errore viene stampato.
- [ ] XSS (F0.d): creare un item chiamato `<img src=x onerror=alert(1)>.nii.gz` e una radice di
      dataset con lo stesso nome; aprire Advanced, il pannello batch e il widget risultati.
      Non deve comparire nessun alert.

### 5.2 Login (S1)

- [ ] La pagina di login mostra il pulsante del provider Keycloak configurato.
- [ ] Login con un utente Keycloak con email verificata: entra e viene creato o collegato l'account.
- [ ] Login con un utente con email **non** verificata: compare un errore comprensibile, non una
      pagina bianca né un traceback, e non si entra.
- [ ] In `deploy/full`: il login funziona con il certificato reale (nessun errore TLS nel log di Girder).
- [ ] La registrazione da `RegisterView` mostra ancora i pulsanti OAuth.
- [ ] Aprire `/api/v1/oauth/provider?redirect=https://example.org/&list=true` e completare il
      login: il redirect esterno deve essere rifiutato.
- [ ] Dopo un login riuscito, `girderToken` non resta nella barra degli indirizzi né nella cronologia.

### 5.3 Pannello DIADEMA e task (F0.b)

- [ ] Pannello di sessione: per ogni tool il badge rispecchia `folder.diadema.<tool>.status`
      (simboli di `status.js`: ⏳ in coda, ↑ upload, ✓ completata, ✗ errore, ⏹ annullata).
      Oggi nessuno scrive lo stato "in corso": durante l'esecuzione il badge resta su ⏳.
      La verifica di "… in corso" è in §5.5.
- [ ] Un run che fallisce mostra ✗ e un messaggio d'errore **senza** percorsi, nomi di file o
      righe di stderr (solo tipo d'errore ed exit code).
- [ ] "Conserva cartella soggetto" oggi non compare nel modulo di FreeSurfer (`tools/freesurfer.js`):
      il default False va verificato via API (`/describe`, già coperto da test).
- [ ] Con lo stato `error`, il messaggio resta visibile anche dopo un reload, non solo nell'alert.
- [ ] Clic rapido su ses-01 e poi su ses-02: il pannello indica ses-02 e Run lancia su ses-02.
- [ ] Due sessioni dello stesso soggetto lanciate una dopo l'altra: i risultati di entrambe
      restano visibili nel widget risultati e nella cartella `derivatives/<tool>/sub-X/ses-Y/`.
- [ ] Un upload dei derivati fallito porta la sessione in errore, non a "completata" senza file.

### 5.4 Viewer NIfTI (F0.c)

- [ ] L'upload di un NIfTI popola i metadati (pannello slice, header) senza ricaricare la pagina
      a mano oltre al primo refresh.
- [ ] Il pulsante "Parse" (`.g-nifti-parse-item`) funziona con un utente con WRITE sull'item.
- [ ] Con un utente con sola lettura il pulsante non è utilizzabile o dà un errore chiaro (403).
- [ ] Viewer: primo/precedente/play/pausa/successivo/ultimo, zoom in/out/reset, auto-livelli,
      window/level, cambio orientamento funzionano su un volume sintetico.
- [ ] Il sidecar JSON viene letto e mostrato.
- [ ] Durante un run DIADEMA in corso, un nuovo parse dell'item **non** fa sparire il badge di
      stato (la scrittura `$set` non cancella più `diadema`).
- [ ] La ricerca globale per un testo NIfTI restituisce gli item attesi.
- [ ] Su un volume sintetico acquisito in sagittale (asse 3 = L-R), il conteggio delle slice
      assiali e lo slider corrispondono all'asse S-I (F0.d).

### 5.5 Job via HTTPS (F1)

Stesse verifiche di §5.3 per ogni tool migrato, più:

- [ ] Run di una sessione: il badge passa ⏳ → … → ✓ e la barra di progresso del **pannello di
      sessione** (nuova in F1) avanza; il progresso arriva da `PUT /job/:id`.
- [ ] Entrare e uscire 5 volte da una sessione con un job attivo: nella scheda Network c'è un solo
      poller per tool e nessuna richiesta dopo il passaggio a un'altra pagina. Lo stesso per il
      monitor batch e per il pulsante "Aggiorna".
- [ ] `#plugins/diadema_pipeline/config` salva anche dopo la rimozione delle impostazioni delle
      cartelle dei worker.
- [ ] Cancel su un job **in coda**: il badge passa a ⏹ annullata entro pochi secondi, senza
      fermarsi su "Annullamento".
- [ ] Cancel su un job **in corso**: "Annullamento" e poi ⏹ quando il worker si ferma; nessun
      risultato caricato dopo il cancel.
- [ ] Il pulsante di reset forzato per job bloccati in "cancelling" non serve più (o non compare);
      se resta, agisce solo su job DIADEMA.
- [ ] Worker fermato a metà job: dopo la scadenza del lease la sessione torna "in coda" e poi
      completa con un altro worker; la UI non resta su "in corso" per sempre.
- [ ] Batch (`BatchLaunchDialog` → `BatchMonitor`): lancio, avanzamento, "Annulla tutto" e
      "Aggiorna" funzionano; non compaiono più riferimenti a `celeryTaskId`.
- [ ] Monitor dei job di Girder (`#jobs`): i job DIADEMA hanno stato e log coerenti col pannello.
- [ ] Ingestione (F1.e): caricando 20 NIfTI insieme l'interfaccia resta reattiva e tutti ricevono
      i metadati; nella ricerca non si trovano più item cercando nome dell'istituto o numero di serie.
- [ ] Il pannello metadati del viewer non mostra `InstitutionName`, `InstitutionAddress`,
      `DeviceSerialNumber`, `StationName` né date di acquisizione, dopo l'upload e dopo "Parse".

### 5.6 Storage S3 (F2)

- [ ] Upload da browser di un NIfTI grande: va diretto a MinIO (nella scheda Network la PUT va
      all'URL prefirmato) e l'item compare con i metadati.
- [ ] Download e visualizzazione dal viewer di un file su S3.
- [ ] Import di un bucket esistente dalla pagina assetstore dell'admin: le cartelle compaiono,
      e dopo l'ingest gli item hanno i metadati NIfTI.
- [ ] Cancellazione di una cartella su S3: la cartella sparisce (coda `local` attiva).

### 5.6b App trame (T0–T5)

Prerequisiti: app avviata contro lo stack dev, un dataset BIDS sintetico con almeno un soggetto
con due sessioni, derivati MRIQC, FreeSurfer e LST-AI sintetici (anche vecchi, senza `ses-`), due
utenti con permessi diversi. Accanto alla checklist servono test automatici del layer dati e del
motore del viewer.

**T1, repository**
- [ ] Login con un utente Girder; con credenziali sbagliate compare un errore chiaro.
- [ ] Ogni utente vede solo collection, cartelle e item a cui ha accesso in Girder (provare con due utenti).
- [ ] Token scaduto o revocato: l'app torna al login senza traceback a schermo.
- [ ] Navigazione collection → soggetto → sessione → item; i tool DIADEMA mostrano lo stesso stato del web client.
- [ ] Ricerca per soggetto, sessione e modalità; i risultati rispettano i permessi.
- [ ] La scheda item non mostra metadati di acquisizione fuori dall'elenco consentito.
- [ ] Utenti, gruppi e permessi: un utente non admin non vede i comandi che non può usare, e se li forza Girder risponde 403.
- [ ] Chiudendo la sessione la cache sul server viene cancellata.

**T2, viewer**
- [ ] Il viewer si apre dalla shell in un processo suo; due utenti hanno viewer separati (lo scorrimento dell'uno non muove l'altro).
- [ ] Avvio senza GPU (OSMesa) e, se disponibile, con GPU (EGL).
- [ ] T1w e FLAIR nei tre piani con orientamento corretto (lettere R/L, A/P, S/I coerenti con un volume sintetico asimmetrico).
- [ ] Window/level, zoom, scorrimento e cursore sincronizzato; coordinate uguali a quelle di un altro viewer sullo stesso file.
- [ ] `aseg` (anche da `.mgz`) con nomi e colori FreeSurfer e legenda; etichette fuori tabella segnalate.
- [ ] Opacità a 0,5 visivamente a metà (non al quadrato).
- [ ] Maschera su griglia diversa: allineata con l'avviso "griglia diversa"; maschera in un altro spazio (bbox disgiunti): rifiutata.
- [ ] Tabelle IQM MRIQC e statistiche FreeSurfer coerenti con i JSON; report HTML MRIQC senza script esterni.
- [ ] Dicitura "risultati di ricerca, non diagnosi" su metriche e lesioni; tool in errore o non eseguito: messaggio chiaro.

**T3, upload e organizzazione**
- [ ] Upload di un NIfTI valido: nuovo item, l'originale non viene toccato.
- [ ] Upload di un file non NIfTI (o NIfTI corrotto): rifiutato con messaggio chiaro.
- [ ] Utente senza WRITE sulla cartella: il 403 di Girder è mostrato, nessun file scritto.
- [ ] Creazione e spostamento di cartelle, modifica metadati; confronto affiancato di due sessioni con slice sincronizzate.

**T4, job**
- [ ] Lancio di un tool su una sessione e in batch; errori di validazione del server mostrati così come sono.
- [ ] Barra di avanzamento e stato coerenti con il web client; un solo polling attivo.
- [ ] Annullamento e reset mostrano lo stato reale restituito dal server.

**T5, deploy**
- [ ] In `deploy/full` l'app è raggiungibile solo via HTTPS dietro nginx e il login passa da Keycloak.
- [ ] Oltre il tetto di viewer contemporanei compare un messaggio, non un errore.
- [ ] Due utenti non vedono la cache né lo stato l'uno dell'altro.

### 5.7 Coorti e batch su larga scala (F3)

- [ ] Pannello coorte: i filtri accettano solo i campi previsti; il conteggio si aggiorna.
- [ ] Un utente vede nel conteggio e nell'export solo le immagini delle cartelle a cui ha accesso
      (provare con due utenti e due collection).
- [ ] Export CSV e TSV: il file si scarica, ha le colonne attese e **nessun** campo identificativo.
- [ ] Coorte salvata: riaprendola ricarica gli stessi id anche se nel frattempo arrivano nuovi dati.
- [ ] Lancio batch da coorte su qualche centinaio di sessioni: il dialogo resta reattivo, il
      monitor pagina gli stati.
- [ ] Le metriche LST-AI sono etichettate come risultati di ricerca, non come diagnosi.

### 5.8 Provenienza (F4)

- [ ] Nei metadati di un derivato compaiono tool, versione, parametri, `job_id`, sorgente e data.
- [ ] Rilanciando la stessa sessione il derivato precedente resta disponibile (nuova versione o
      nuovo item), non viene sovrascritto.

---

## 6. Rischi aperti

- Fino a F1.c i worker con volumi persistenti tengono su disco dati derivati dei pazienti.
- Fino a F1.c chi ha WRITE su una cartella può scrivere risultati DIADEMA arbitrari.
- Fino a F1.c ogni job riceve un token utente di 24 ore con accesso a tutti i dati dell'utente.
- S1 richiede che la CA di Keycloak sia nel bundle del container in `deploy/full`.
- Fuori dall'alfa: submitter SLURM, scope token per sessione, libreria di import massivo,
  anonimizzazione e defacing in ingresso, accordi GDPR con gli enti esterni.

## 6 bis. Federazione fra istituti (decisioni dell'utente, 2026-12-24)

Analisi dell'agente architetto (strade B + C) del 2026-12-24; decisioni:

1. **I dati restano nell'istituto.** Nessuna copia del grezzo, nemmeno pseudonimizzato. Escono solo
   aggregati, righe pseudonime e derivati marcati come condivisibili, decisi dall'istituto che li ha.
2. **Provider di identita' comune: probabilmente no.** Valutare entrambe le strade: un realm Keycloak di
   progetto che fa da broker verso gli IdP degli istituti, oppure un IdP per istituto con account o API key
   per istanza. Ogni istanza decide da se' sui propri gruppi (`proj-<P>`), mai sull'appartenenza dichiarata
   da un'altra.
3. **Servono entrambi i livelli:** aggregati con soglia minima di conteggio (L0) e righe per immagine
   pseudonime (L1, id opachi, senza percorsi, nomi di dataset ne' `participant_id`), piu' un **catalogo
   sfogliabile** dai ricercatori dei centri del progetto. Le righe pseudonime restano dati personali:
   servono accordo fra gli istituti e DPIA prima di usarle con dati veri.
4. **Calcolo sui dati di un altro istituto (C): approvazione entro regole di progetto.** L'istituto che ha i
   dati fissa la politica (tool e varianti ammessi, numero massimo di sessioni, scadenza); dentro la politica
   la richiesta parte in automatico con un account di servizio di progetto locale e i worker locali, fuori
   serve il responsabile dei dati. I derivati restano dove sono i dati.

Conseguenza sul codice di oggi: la route coorte filtra per READ, e READ in Girder permette di scaricare;
il catalogo federato richiede route di progetto dedicate (L0/L1) e il lancio senza WRITE sul grezzo
(registro #40). Passi nell'alfa: due istanze dev con un Keycloak di prova, #40, F4; il resto (livelli con
soglia, audit, richieste di calcolo, id opachi, catalogo, hub) dopo l'alfa. Il catalogo comune lo gestisce il PI
del progetto, o le persone che delega, che ne risponde ai fini GDPR (ruolo "project admin" sull'hub,
deleghe registrate). Gli istituti accettano un account di servizio di progetto locale con READ sul grezzo,
usato solo dai job approvati sui worker locali. Soglia minima k: la fissa il PI del progetto, predefinita
5 (celle e totali sotto 5 non mostrati, con soppressione complementare).

## 7. Problemi e ridondanze aperti (registro del 2026-12-24)

Priorita': **A** = correttezza o sicurezza, da chiudere nell'alfa; **B** = ridondanza o attrito, da pulire
quando si tocca la zona (assegnato); **C** = dopo l'alfa. Colonna "chi": agente a cui va il lavoro.

| # | Problema | Dove | Pr. | Chi / quando |
|---|---|---|---|---|
| 1 | `_update_generator_version` riscrive la versione nel `dataset_description.json` esistente: i vecchi output risultano prodotti dalla versione nuova | rest.py | A | fatto, da committare |
| 2 | Revisione di sicurezza di `bids_import` e `nifti_viewer` mai fatta | plugin | A | code-reviewer, prima di Fine |
| 3 | Girder rifiuta gli upload sotto 10 GB liberi (`GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES`): non documentato nei deploy | deploy/*/README | A | fatto, da committare |
| 4 | Licenza FreeSurfer controllata solo quando un binario la verifica (dopo un'ora): controllo all'avvio del worker | freesurfer-worker, hive-worker | A | fatto, da committare |
| 5 | Versione minima dello strumento nel manifest (`min_version`) | manifest.py, runner | B | fatto, da committare |
| 6 | Il worker conta i file non caricati ma non dice il motivo per categoria (link, nome, dimensione) | runner.py | B | fatto, da committare |
| 7 | `upload_derivative` e `upload_target_file` ripetono lo stesso blocco | hive_worker/__init__.py | B | fatto, da committare |
| 8 | Dopo F1.f servono solo ai job Celery residui: route PUT processing, propagazione item → sessione, `forceJobCancelled`, `cleanupStuckJobs`; `_superseded_caller` irraggiungibile | rest.py | B | `_superseded_caller` rimosso, da committare; il resto resta finche' esistono job Celery aperti |
| 9 | Impostazioni `mriqc_output_dir`, `subjects_dir`, `lstai_output_dir` e sezione admin senza effetto; parametri di route `outputBaseDir`, `keepWorkDir`, `subjectsDir`, `useGpu` morti | settings.py, rest.py, ConfigView.js | B | fatto, da committare |
| 10 | Moduli statici di FreeSurfer e LST-AI visibili senza manifest approvato (il lancio da' 400) | web_client tools/ | B | fatto, da committare |
| 11 | Elenco fisso dei tool in `_tool_config` (`freesurfer`, `lstai`); `threshold` ammesso solo per lstai | rest.py, manifest.py | B | fatto, da committare; per `threshold` in manifest di altri tool va tolto da `_RESERVED_PARAMS` (manifest.py) |
| 12 | Doppione `STATUS_LABELS` in `html.js` | web_client | B | fatto, da committare |
| 13 | Route item-level `derivatives_root`/`participant_label` rimaste da P0 | rest.py | B | fatto, da committare |
| 14 | `config-*.toml` di MRIQC non distinti per sessione; "una modalita' alla volta" riconosciuto dal testo del messaggio | runner/manifest mriqc | B | config: fatto, da committare; il messaggio non è più emesso dal server, resta codice morto in girder-bids-client/errors.py |
| 15 | Nessun timeout sulla validazione del dataset; Cancel non per `job_id`; lo storico non mostra i job senza bersaglio | rest.py, targets.py, client | B | timeout (server, job sui bersagli) e cancel per `jobId` fatti, storico fatto, da committare; il client non manda ancora `jobId` |
| 16 | Cache delle impostazioni per processo in `_pull_worker`; una `/tmp` per worker (pulizia all'avvio) | pull_jobs.py, hive_worker | C | shortcut documentati |
| 17 | Un solo processo Girder consegna ai worker push; presa del job non atomica fra piu' dispatcher | pull_jobs.py | C | F1.j PoC (P1) |
| 18 | Nessuna priorita' ne' equita' fra utenti nella coda; tetto di job in corso per utente | pull_jobs.py | C | dopo l'alfa |
| 19 | Blocco `resources` nel manifest (classe di worker scelta per input) | manifest | C | dopo l'alfa |
| 20 | CA interna per KEDA (`/custom/ca` o `authMode: tls`) non provata | deploy/remote-worker | C | prova su cluster |
| 21 | `deploy/full`: l'utente RabbitMQ `remote-worker` resta nel volume dopo l'aggiornamento (da togliere a mano) | CHANGELOG | C | documentato |
| 22 | Alias `/diadema_pipeline` | rest.py | C | voluto, fino ai nomi |
| 23 | FreeSurfer: recon-all completo non provato (licenza); LST-AI non provato con l'immagine vera | worker | C | sospeso per decisione del 2026-12-24 |
| 24 | Mount FUSE reale non provato (AppArmor dal terminale snap) | girder-bids-client | A | utente, da terminale normale |
| 25 | Pannello coorte: il menu "Dataset" si ricava da `cohort?limit=0` (vuoto oltre 20.000 immagini); serve `GET cohort/datasets` | cohort.py | B | fatto, da committare |
| 26 | Batch da coorte su un solo dataset (`rootFolderId` obbligatorio): batch su più dataset | rest.py | C | dopo F4 |
| 27 | `MAX_BATCH`/`NUMERIC` nel client duplicano `_MAX_BATCH_TARGETS`/`_NUMERIC` del server | web client | C | pulizia |
| 28 | `BatchPanel` chiama `batch/targets` per ogni tool, anche quelli rifiutati (400 LST-AI in console); `BatchLaunchDialog.maxTargets` inutilizzato | web client | B | fatto, da committare |
| 29 | Colonna `variant` nella tabella coorte | cohort.py | B | fatto (`variant_<tool>`), da committare |
| 30 | Viewer: due cache (`NiftiFileModel` e `volumeCache`), la base si scarica due volte; zoom duplicato; `_loadJsonMetadata` chiamato due volte; `dragMode: 3` fa zoom con la rotella | nifti_viewer | C | pulizia |
| 31 | LUT FreeSurfer copiata nel bundle: verificare la licenza prima di distribuire | nifti_viewer | A | prima del rilascio |
| 32 | Dev: coda `local` con ~1750 messaggi (un `nifti_ingest` per ogni NIfTI caricato, anche non valido: 2000 upload di prova bloccano per oltre un'ora cancellazioni e copie, che usano la stessa coda; valutare una coda separata per l'ingest); code `diadema_mriqc`/`freesurfer`/`lstai` senza consumer | dev | B | da indagare |
| 33 | bids_hive non apre ancora `#nifti/compare` dai risultati | web client | B | widget `viewer` dopo F4 |
| 34 | Client: riconoscimento del messaggio "una modalita' alla volta" ormai morto (`girder_bids/errors.py` ~103 e `tests/test_cli.py`) | girder-bids-client | C | pulizia |
| 35 | FreeSurfer 8.1.0: `mris_volmask --parallel` dichiara invalida la licenza (race) | freesurfer-worker/Dockerfile.push | A | risolto con il wrapper `/opt/fs-fix/mris_volmask` che toglie `--parallel`: recon-all completo `-all` riuscito il 2026-12-24 (job 6b2cec8d…, 1,2 h, mris_volmask "serially", 283 file caricati, 1 oltre 100 MB saltato). Causa upstream non confermata (race nella lettura della licenza) |
| 36 | Valutazione (utente, 2026-12-24): mount FUSE di una selezione da manifest con dati misti di piu' collection (vista virtuale, sola lettura) | girder-bids-client | C | da rivedere insieme al mount FUSE |
| 37 | Valutazione (utente, 2026-12-24): federazione fra istituti con Girder + suite BIDS (lavoro sui dati altrui, pagina comune che aggrega piu' dataset) | architettura | C | decisioni in §6 bis (2026-12-24) |
| 38 | Coorte salvata come query: conservare i filtri come ricerca da rieseguire e condividerla col gruppo (oggi snapshot di id, solo del creatore) | cohort.py | B | rimandato |
| 39 | Client: metodi `h.cohort(...)` (ricerca, `cohort/datasets`, export, coorti salvate) | girder-bids-client | B | rimandato |
| 40 | Il lancio di sessione e il batch chiedono WRITE sulla sessione grezza anche se i derivati vanno altrove: separare in READ sulla sessione + WRITE sulla radice dei derivati (analisi federazione, passo 3) | rest.py | A | girder-plugin-developer, prossimo giro |
| 41 | Strati richiesti ricordati fra i soggetti: uno strato assente torna nei soggetti successivi che lo hanno (decisione 2026-12-24). Viewer: cambio di soggetto/sessione (selettore, precedente/successivo, strati rimappati per nome BIDS) e vista affiancata (N istanze NiiVue, cursore mm o relativo con avviso, `panels=` nell'URL); rischio: stesso NVImage condiviso fra pannelli contamina le impostazioni (spike prima) | nifti_viewer | B | decisioni 2026-12-24: ordine delle cartelle del dataset; cursore relativo con avviso fra soggetti (mm se stesso soggetto o stesso `space-` di template; fra sessioni dello stesso soggetto mm con avviso di coregistrazione, confermato 2026-12-24); max 4 pannelli e 16 strati; etichette `sub-*` pseudonime, selettore con ricerca. Passi 1-3 in corso |
| 42 | QC generico, dichiarato dal manifest di ogni tool (decisione dell'utente 2026-12-24: recon-all e' solo un esempio, i processing possono essere molti e custom): blocco `qc` nel manifest (`unit: session|image`, `layers` con base/etichette/contorno/superfici, `report` facoltativo, `outcomes`), validato da manifest.py, percorsi solo nei derivati del tool, Test + Approve; recon-all, MRIQC (unit image) e LST-AI come manifest d'esempio; nessun codice per tool nel viewer o nel server. Anche su insiemi personalizzati (decisione dell'utente 2026-12-24): un insieme di rassegna = elenco di casi, ogni caso un gruppo di strati con ruolo (es. coppie segmentazione + immagine, T1 + T2 per valutare una registrazione), creato da un batch col preset del manifest, dalla coorte con una regola sui nomi BIDS o a mano; i preset sono solo scorciatoie, il motore e' generico. QC v1 approvato (2026-12-24, col parere del ricercatore): insieme da regola BIDS sulla coorte (coppie mancanti elencate), da TSV, da batch col preset del manifest; contorno, opacita', flicker A/B (tasto F), nome file e orientamento visibili; esito pass/fail/review per caso con motivi predefiniti multipli (estendibili) e nota; tastiera 1/2/3, spazio, Z; prefetch del caso successivo; export CSV unibile a participants.tsv e in derivatives/qc/; piu' valutatori con cieca minima (ognuno vede solo i propri esiti finche' la rassegna e' aperta). Dopo: conflict e gruppo di valutatori, mosaico di triage (primo candidato), checkerboard, colormap per caso, selezione a mano, client Python. Niente punteggio 1-4. Prima formulazione: preset "QC recon-all" (T1, brainmask, aparc+aseg, poi superfici) e esito pass/fail/review per sessione, tool e variante. Decisioni 2026-12-24: valuta il ricercatore responsabile del progetto e le persone che autorizza (gruppo di rater gestito da lui, con READ sulla sessione); piu' rater con storico (collection solo aggiunte, esito `conflict` se discordi); nuovo run → esito `stale`; nota facoltativa del rater, visibile ai rater del progetto e a chi il ricercatore autorizza (es. un clinico), mai in coorte, export, log o federazione; in coorte solo il valore chiuso `qc_<tool>`. Valutazione cieca: durante la valutazione un rater non vede gli esiti degli altri. Superfici white/pial (approvate 2026-12-24, dopo le correzioni del viewer): NiiVue `NVMesh.readMesh` + shader `Crosscut` 0,5 mm, white gialla e pial rossa, solo con base allineata agli assi (T1.mgz), solo dello stesso sub/ses; c_ras da orig.mgz se il footer non lo ha; spike in scratchpad/surface-spike. Route in bids_hive, slot `layers` nel registry di nifti_viewer. S4 fatto (2026-12-25): insieme da batch col preset `qc` del manifest approvato (`source=batch`) | bids_hive, nifti_viewer | B | piano dell'architetto in 7 passi; dopo F4 passo 1 e le correzioni del viewer |
| 43 | Rassegna QC di un batch (2026-12-24): modalità di LayerView (`#nifti/review`), non vista nuova; niente worker con viewer remoto. Piano dell'architetto R0-R8: R0 spike `setSliceMosaicString` e misura del cambio sul posto; R1 cambio soggetto sul posto (stessa istanza NiiVue, scansione candidati solo su richiesta); R2 cache sulla memoria decodificata; R3 = #42 (diadema_qc); R4 widget `layers` nel display del manifest (preset FreeSurfer, LST-AI); R5 `GET bids_hive/review/queue` (tool, variante, batch/coorte, solo il proprio esito, file per ruolo in una chiamata, fallite e senza output incluse, variante via diademaProvenance finché manca F4 passo 2); R6 rassegna (prefetch 2, tasti 1/2/3/Z/spazio, mosaico di triage, link da batch e coorte); R7 export TSV esiti senza note; R8 dopo l'alfa (snapshot dal worker solo se R0 fallisce, in derivatives/<tool>[-variante]/…/figures/). Esito cieco per i rater, il PI e i delegati (gestore QC) vedono tutto: consenso e `conflict` mai scritti sulla cartella (`getSessionResults` espone tutto `folder.diadema` a chi ha READ), calcolati alla lettura con controllo di ruolo; coda, coorte, export e stato del batch mostrano al rater solo i propri esiti e note; `view=all` 403 per i rater; test di permesso in `test_review.py` su tutte le route | nifti_viewer, bids_hive | B | dopo F4 passo 1 e #41 passi 1-3; decisioni aperte: fonte della coda, `qc_<tool>` in coorte visibile a chi, unità MRIQC |
| 44 | BUG: `getBatchStatus` (rest.py ~2599-2635) non ricontrolla READ sulle cartelle dei target: dopo una revoca restituisce ancora `subjectLabel` e `path` | bids_hive | A | CHIUSO: corretto in `6d1941a` (2026-12-24), verificato il 2026-12-26 con `test_launch_access.py` |
| 45 | Ridondanze di F4 passo 1 da pulire: validazione del nome della variante in `_validate_run_params` e in `variants.resolve`; regex della versione ripetuta in rest.py, variants.py, hive_worker/__init__.py; `targets._kwargs` duplica `variants.job_kwargs` (e il parsing delle kwargs in `_prune_tree`) | bids_hive, hive-worker | C | pulizia dopo lo sviluppo |
| 46 | Dicitura LST-AI "Research results, not a diagnosis" assente dal widget `metrics` generato dal manifest (c'è solo in `html.js` e nella coorte): con il manifest LST-AI approvato sparisce, F0.d non è più vero | bids_hive web client | A | dopo il commit di F4 (stesso `manifest.js`); meglio dichiararla nel manifest (display) e mostrarla sempre |
| 47 | Configure offre ancora i campi del widget MRIQC/FreeSurfer (`widget_fields_*`), senza effetto con un manifest approvato | bids_hive | C | togliere o limitare ai tool senza manifest, alla pulizia |
| 48 | Log di MRIQC e LST-AI non raggiungibili dal pannello (solo FreeSurfer `.log` come link); i widget sono solo `metrics` e `files` | bids_hive, manifest | B | FATTO (stream C): comando "Logs" lato client (pannello sessione e item, widget risultati); manifest invariati. Resta: log dei job sul dataset intero dal pannello batch |
| 49 | Defacing opzionale (I6) assente dalla UI di bids_import, senza stato nel piano | bids_import | B | da pianificare |
| 50 | Legenda delle etichette e LUT personalizzata nel viewer (architetto 2026-12-24): L1 `utils/labels.js` `labelStats` per frame (sostituisce `presentLabels`, ~2x più veloce misurato su aparc+aseg 256³: 74 ms contro 154; voxel, mm³, centroide); L2 `parseLut` dseg.tsv / FreeSurferColorLUT.txt / ITK-SNAP con validazione (1 MB, indici 0-65535, >16383 "not drawable", righe malformate segnalate); L3 legenda (ricerca, show/hide all filtrati, `unknown N` sempre visibili, clic → centroide agganciato al voxel più vicino, colore nero sostituito); L4 export TSV lato client (`index,name,voxels,volume_mm3`, avviso "voxel count, not aseg.stats", nome con sole entità sub-/ses-/desc-, nomi protetti da formule); L5 LUT da item Girder con BrowserWidget del core, `lutItemId` nell'URL, avviso se non accessibile, upload dal viewer rimandato (istruzioni nel selettore); L6 aggiornare docs/frontend-da-portare.md. Limiti NiiVue: alfa della LUT solo sì/no, niente opacità per etichetta; col contorno serve una copia mascherata per nascondere etichette. Default presi: etichette nascoste non nell'URL, dseg.tsv cercato anche risalendo (ereditarietà BIDS), VIS di ITK-SNAP ignorata. Decisioni dell'utente: clic sul nome = vai al centro e isola (secondo clic ripristina); isolare una sola etichetta o un gruppo dalla ricerca (es. "hippocampus" → sinistro e destro) con "Show only matches"; col contorno, copia mascherata per nascondere etichette | nifti_viewer | B | dopo il commit del viewer in revisione; spike sul contorno e misura su aparc+aseg vero prima di L3 |
| 51 | Nessun linter nei web client: un `import` mancante ha rotto il caricamento di nifti_viewer senza che i test node lo vedessero. Aggiungere ESLint (`no-undef`, `no-unused-vars`) a `build-frontend.sh` o alla CI | tutti i web client | B | FATTO in sviluppo (2026-12-26): ESLint 10 in `tools/lint/`, `lint-frontend.sh`, chiamato da `build-frontend.sh` se installato e dal code-reviewer; 4 errori corretti |
| 52 | Revisione di sicurezza #2 (2026-12-24), nessun critico/alto. Medi: M1 NIfTI con pixdim/affine non finiti → 500 su tutta la cartella (nifti_viewer `__init__.py`); M2 participants.tsv con `1e999` o campo > 128 KB fa fallire la promozione a metà (bids_import `participants.py`, `promoteStaging`); M3 `parseNifti` legge il sidecar senza limiti e copia tutto il NIfTI su disco (anche nel task su `local`). Bassi: B1 percorso temporaneo nel messaggio d'errore, B2 `parseNifti` restituisce l'item non filtrato, B3 `ProtocolName`/`SeriesDescription` testo libero ricercabile, B4 promozione concorrente senza claim atomico | nifti_viewer, bids_import | A | M1 corretto in `bc7f5fd`; il 2026-12-26 risultano corretti anche M2, M3, B1, B2, B4. Resta B3 (testo libero ricercabile) |
| 53 | Prova F4 nel browser (2026-12-24): (a) un body JSON con Content-Type sbagliato veniva ignorato e `dryRun` perso → due job FreeSurfer veri partiti per errore sul dev (annullati, stato di sub-mni ripristinato a mano); (b) lancio di sessione con nome vuoto non vedeva i risultati precedenti alle varianti; (c) conferma povera o assente (cartella, parametri, saltate). Correzioni in corso: 400 su body non JSON, 409 sui risultati storici, conferma sempre con cartella/parametri/motivi | bids_hive | A | risolto in e253a36 (verificato dal vivo: 400, nessun job) |
| 54 | Vista affiancata, primo giro (2026-12-24): esclusi superfici, label, 3D, zoom/scala sincronizzati, frame 4D, riordino strati. Dalla prova del ricercatore, per la revisione di coorte: P/N e cambio di soggetto/sessione per tutti i pannelli insieme (oggi un selettore per pannello), zoom e scala in mm sincronizzati come FSLeyes | nifti_viewer | B | aperto; collegato a #43 |
| 55 | Redesign del viewer approvato (2026-12-24, analisi del designer in Chrome + sessione del ricercatore): un solo viewer con 1/2/4 pannelli; "Open in viewer" nella pagina dell'item al posto di "Add layer"; dialogo "Open image" (soggetto, sessione, ricerca) con "New panel" e "Overlay on panel N"; una colonna di controlli per il pannello attivo; cursore, zoom e pan collegati alla stessa scala; P/N su tutti i pannelli che salta i soggetti senza volumi. Passi: 1 bug (P/N bloccato, "loading ..." infinito, errori leggibili, Window/Level, 1280x720, avviso superfici), 2 Open in viewer, 3 Open image, 4 scala e zoom (spike), 5 pannello attivo e colonna unica (label nei pannelli), 6 superfici nei pannelli, 7 unificazione, 8 QC #42/#43. Link items=/layers=/panels= compatibili, server invariato. Dalla sessione del ricercatore, fuori dal viewer: ricerca rapida della coorte non filtra (e svuota la tabella), pannello BIDS Hive solo dalla pagina dell'immagine, campo "Dataset root (folder ID)" nel modulo FreeSurfer. Stream C: selettore di cartella FATTO; pannello di sessione verificato funzionante con i modi di default (sull'istanza `diadema.panel_modes` ha session/subject/item = hidden: da rimettere in Config); ricerca rapida = quella globale del core, svuotamento non riprodotto, nessuna modifica Passi 1-3 fatti (797939a, 7e21f0e). Spike passo 4 (2026-12-25, NiiVue 0.65): `broadcastTo`/`syncWith` copiano `pan2Dxyzmm` com'e' (zoom relativo al campo di vista di ogni volume, pan attorno all'origine) e solo se il canvas ha il focus: non danno la stessa scala. Si calcola invece il `pan2Dxyzmm` di ogni pannello dai pixel/mm letti da `screenSlices` (`linkedPans`). Passi 4-7 fatti (non committati, da rivedere): scala/zoom/pan collegati (misurati 85,8 mm ogni 60 px in entrambi i pannelli), pannello attivo e colonna unica, superfici nei pannelli, `PanelView`/`PanelGridView` rimossi; base obliqua con `setSliceMM(true)`. Restano: passo 8 (QC, fermo), pannelli bassi con 3-4 pannelli a 720p, prova su GPU vera | nifti_viewer, bids_hive | A | passi 4-7 da rivedere |
| 56 | Dalla revisione del filone A (#40/#44/#46, 2026-12-24), rinviati: (a) dopo una revoca il creatore legge ancora `sub-X / ses-Y` nel titolo dei propri job da `GET /job` (preesistente, canale non chiuso da #44); (b) `_case_clash` gira prima del controllo sui derivati: chi ha sola READ e indovina una variante a meno delle maiuscole riceve il nome esistente; (c) CHIUSO (2026-12-25): la radice esplicita si carica con READ, la scrittura si controlla sui derivati come per quella implicita; (d) in upload non si controlla l'ACL delle sottocartelle `sub-/ses-` sotto la pipeline (preesistente) | bids_hive | C | (a), (b) corretti e (d) coperto da test per alfa-2 (2026-12-26) |
| 57 | QC v1, rinviati dalle revisioni (2026-12-24): `PUT qc/:id` (nome, motivi in aggiunta); valutatori attuali non restituiti da `GET qc/:id` (la pagina li sostituisce alla cieca); elenco insiemi N+1; esito accettato in una finestra di una richiesta durante `close`; `dseg.tsv` fuori dalla revision; `stale` per sola dimensione sui file senza sha512; item cancellato o ricreato contato come non leggibile; nessun avviso uscendo dal viewer di revisione con una bozza (solo Z/spazio lo controllano); un motivo spuntato su un Pass attiva Save ma viene scartato senza avviso; Ctrl+Invio solo dentro la nota; un login che è una stop word inglese (ricerca `$text` di `GET /user`) risulta ignoto; dopo una Create il pannello Manage si ridisegna e perde i login scritti; la suite bids_hive è andata a ~5 s per test (forse per le reinstallazioni nello stesso container), da ricontrollare. da S4: nessun `report` sui casi (`reportItemId` vuoto); target saltati da `skipCompleted` presi dal job che ha scritto i risultati della variante (`existing.jobs[0]` o `legacy`), mai dallo stato della cartella; `origin` senza tool e digest del manifest (dopo una nuova approvazione l'indice `overlay` dei mancanti puo' indicare un altro strato); con `unit: image` e `inputs` vuoto la sessione sparisce senza finire nei mancanti; l'elenco delle batch mostra solo le proprie, senza variante; uscite non legate al job della batch (un rilancio della stessa variante mostra i file piu' recenti); nessun link "Review in QC" dal BatchMonitor | bids_hive, nifti_viewer | B | dopo la prova del ricercatore |
| 58 | Esecuzione di prova "Test run" (idea dell'utente 2026-12-25, approvata dal ricercatore, che la preferisce alla sua "prova/pubblicata"). Casella al lancio di sessione, di solito su poche sessioni con un'etichetta comune (Python/CLI fa il ciclo; casella nel web). Il job **non scrive nulla sul dataset**: niente stato `diadema`, coorte, storico, `derivatives/` condivisi, claim. **Scelta chiave:** il job di prova non ha `sessionFolderId` ma un campo proprio (sessione + cartella di destinazione), come i job `diademaTarget`: sync, propagazioni, reset e coorte non lo vedono e un ramo dimenticato fallisce invece di scrivere sul dataset. Output in `Private/run_<AAAAMMGG-HHMM>_<tool>/` del chiamante, cartella scelta dal server (il client passa solo l'etichetta, mai un id): dataset derivato BIDS autonomo con `GeneratedBy`, `SourceDatasets[].URL` e `DatasetLinks.raw` = `DatasetDOI` del grezzo se c'è, altrimenti URL API della cartella Girder senza token (non `../..`), `Sources` come `bids:raw:…`; riepilogo in `code/run_config.json` scritto al lancio (parametri richiesti ed effettivi, versione tool, digest manifest, override, sessioni, worker); esiti per job in `logs/`, non nel riepilogo. Stato letto dal Job (`run.wait()` del client oggi legge la cartella) ed elenco "le mie prove"; annullamento con il cancel del Job. **Codice** (il worker scrive con `POST job/:id/derivative` e `job/:id/results`, non `PUT processing`: si devia quasi tutto lato server): `runSessionTool` salta claim, `variants.reserve`, stato item, `_plan_run`, `results_exist`; ramo in `_registered_pull_job`/`_reading_job` (altrimenti 409); `uploadDerivative`/`postResults` verso la cartella di prova e risultati sul Job, senza `_write_root`, `_prune_tree`, `check_version`; `_ensure_derivative_dataset`/`_write_provenance` con cartella esterna. `pull_jobs.py`, job type e manifest invariati; da verificare ripresa FreeSurfer e letture del worker. Test: dopo una prova sessione, item, coorte e `derivatives/` invariati; un token di prova non scrive altrove. **Dati clinici** (l'albero recon-all contiene la testa, i report MRIQC immagini; revoca e cancellazione del dataset non raggiungono la copia): stesso permesso del lancio vero (WRITE sui derivati), tetto di sessioni (es. 10), avviso al lancio, id del dataset sorgente registrato sulla cartella di prova perché l'admin trovi e cancelli le prove di un dataset (da non rimandare). Pubblicare = rilanciare senza casella dal riepilogo (ricalcolo, ore con recon-all; avviso se il worker è cambiato). Rinviati: batch da interfaccia, confronto integrato, QC e viewer sulle prove, copia diretta nel dataset, scadenza, quote. "Prova/pubblicata" resta solo come idea separata per marcare la variante ufficiale | rest.py (lancio, upload, results, job lookup), web client lancio, client girder_bids | C | dopo l'alfa |
| 59 | Deploy dell'alfa su un cluster Kubernetes (decisione dell'utente 2026-12-25, da fare nei prossimi giorni, non ora). Oggi `deploy/` ha solo stack Compose; in K8s c'è solo il worker remoto (`deploy/remote-worker/`, ScaledJob KEDA e Deployment). Vincoli da rispettare: Girder a **una replica** per il dispatcher (`DIADEMA_DISPATCHER=0` su ogni altro processo); il consumer della coda `local` (celery-worker) accanto a Girder con lo stesso assetstore (volume RWX o assetstore condiviso) e accesso a Mongo; RabbitMQ e Redis interni; TLS all'Ingress al posto di nginx + `init-certs` (CA del cluster per i client, `REQUESTS_CA_BUNDLE` e bundle di CA per Keycloak, apertura S1); worker push come Service interni (URL http ammessi solo per `*.svc`), worker pull invariati; segreti come Secret (admin, worker, licenza FreeSurfer), mai nelle immagini; Mongo con autenticazione (punto della pulizia di sicurezza); `bootstrap_girder.py` come Job. Da decidere: manifesti semplici o Helm, storage class, registry delle immagini, GPU per LST-AI | deploy/ (nuovo deploy/k8s) | B | nei prossimi giorni, dopo i commit in corso |
| 60 | Viewer, minori rinviati dalla revisione del 2026-12-25: aggiungere il terzo pannello sovrascrive l'avviso "Not available for sub-…" (`_notify` unico); ricaricando su `#nifti/compare` la voce "Viewer" del menu non risulta attiva (aggiunta dopo l'evidenziazione del core); il BrowserWidget di "Choose an image" e della LUT usa `validate` statico (avviso "Static validation is deprecated" del core); ogni apertura del dialogo crea un BrowserWidget figlio che vive fino alla chiusura della vista. Screenshot di Chrome in timeout con un modale aperto (non un difetto del viewer) | nifti_viewer | B | quando si tocca il viewer |
| 61 | BUG viewer (segnalato dall'utente il 2026-12-26, su alfa-1 nel cluster): le etichette di orientamento (A, R, ...) si sovrappongono alle immagini. Da riprodurre: vista (pagina dell'item o `#nifti/compare` con 1/2/4 pannelli), dimensione della finestra; probabile `isOrientationTextVisible` di NiiVue dentro fette piccole o nella griglia | nifti_viewer | B | da riprodurre e correggere dopo i test di alfa-1 (la correzione non entra in alfa-1) |
| 62 | BUG (segnalato dall'utente il 2026-12-26): (1) quando il worker muore Girder non aggiorna lo stato del job, che resta RUNNING fino alla scadenza della lease; (2) il job viene rilanciato in automatico con le stesse risorse e fallisce di nuovo, a ripetizione. Dettaglio: comportamento di Girder con un worker che muore per OOM (segnalato dall'utente il 2026-12-26, prova C3 FreeSurfer sul cluster). (a) Il job resta RUNNING fino alla scadenza della lease (`LEASE_SECONDS` 300 s, `pull_jobs.py:42`) anche se il pod è già morto: l'utente vede 4 job "in corso" con 2 pod vivi, e KEDA non crea pod perché la coda non conta i RUNNING. (b) Il motivo registrato è "Lease expired: worker unreachable": l'OOM non si vede né nel job né nella pagina. (c) Il job torna in coda con le stesse risorse e va di nuovo in OOM: i 3 tentativi (`MAX_ATTEMPTS`) si consumano su un errore certo. (d) Il manifest dichiara la memoria (`resources.memory_gb` 8 per FreeSurfer) ma nulla la confronta con il pod che lo esegue. Proposte: il worker esegue il tool come processo figlio e, se il figlio muore per SIGKILL con memoria vicina al limite del cgroup (`memory.events` `oom_kill`), chiude il job in errore "out of memory (limit X GiB)" senza attendere la lease; niente rilancio automatico dopo un OOM (o un rilancio solo su una classe di worker più grande, #19); nello stato del job "worker lost, retry at hh:mm" invece di RUNNING; il worker dichiara al claim la memoria del suo cgroup e il dispatcher rifiuta i job il cui manifest chiede di più | bids_hive `pull_jobs.py`, hive-worker, manifest | A | alfa-2; nel frattempo memoria dei pod FreeSurfer a 26 GiB |
| 63 | BUG client (2026-12-26, C2 sul cluster): `Batch.wait` di girder_bids si ferma alla prima risposta 5xx di Girder (riavvio di MongoDB): serve un ritentativo con attesa crescente sugli errori transitori (5xx, connessione) | girder-bids-client | A | alfa-2 |
| 64 | Lancio dei batch lento: 170 sessioni accodate in 69 s (una richiesta, ~0,4 s a sessione); da profilare `_claim_session` e la creazione dei Job | bids_hive `rest.py` | B | alfa-2 |
| 65 | Deploy k8s (2026-12-26): `imagePullPolicy: Always` negli ScaledJob fa cadere i pod in ImagePullBackOff quando Harbor è fermo (immagini per digest: `IfNotPresent` basta); il componente `freesurfer-keda` ha ancora 16Gi (servono richiesta ~20-24 GiB e limite ~45 GiB per il picco di SynthSeg); i nodi FreeSurfer vogliono `discard_unpacked_layers` in containerd o un disco immagini > 75 GB (l'immagine occupa ~41 GB su containerd); il registry di Harbor ha un PVC RWO su un solo nodo (nodo giù = pull fermi) | deploy/k8s, docs | A | alfa-2 |
| 66 | Memoria massima per job: Prometheus a 30 s non vede i picchi brevi; il worker legge `memory.peak` del cgroup e la scrive nel log del job e nella provenienza (con `WORKER_MAX_JOBS=1`) | hive-worker | B | alfa-2, con #62 |
| 67 | BUG BIDS (prova B2, 2026-12-26): `GeneratedBy.Version` = `unknown` nei derivati di batch MRIQC e `toolVersion` nullo in ~metà dei job (95/170): probabile timeout di 10 s di `mriqc --version` su nodo carico (`hive-worker/hive_worker/mriqc.py:50`, idem `runner.py`); il primo job scrive `unknown` e `_ensure_derivative_dataset` (`rest.py`) non lo sostituisce più, e `check_version` salta il controllo. Correzioni: versione dal manifest/immagine (o timeout più lungo e riprova), sostituire `unknown` quando arriva la versione vera, aggiungere `GeneratedBy.Container` (immagine per digest); README e `Authors` nel derivato (due avvisi del validatore). Nel paper: "0 errori" vale con il `.bidsignore` dei file propri di MRIQC | hive-worker, bids_hive `rest.py` | A | alfa-2 |

## Classi di worker small/large (#19, #62 passo 6): non fatte, cosa servirebbe

In alfa-2 (1.0.0b2) il worker dichiara la memoria, il dispatcher rifiuta i job che non ci stanno e dopo un OOM non
si rilancia. Per promuovere da soli un job andato in OOM a un worker più grande servirebbero:

- sul job, la memoria minima richiesta (`limite + 1` dopo un OOM), usata da claim e conteggio della coda;
- rimettere il job in `QUEUED` solo se esiste un worker registrato più grande, altrimenti `ERROR`;
- due ScaledJob per tool (small e large), due voci in `diadema.workers` con gli stessi tool, e la soglia nella URL
  della coda (`/bids_hive/workers/queue?min=16`), o KEDA crea pod small per job large;
- per i worker push, la memoria di `/health` è già disponibile al dispatcher.

| 68 | BUG worker (prova C11, 2026-12-26): un PUT di solo log che fallisce per rete o 5xx viene scartato (`hive-worker/hive_worker/__init__.py:193-195`) e la posizione nel log del tool avanza comunque (`:238`): righe perse nel log del job (in 1 job su 10 manca "MRIQC finished in … s"; causa non verificata) | hive-worker | B | alfa-2 o dopo |
| 69 | Metodo C11 su alfa-2: MRIQC non è deterministico (CLI contro CLI: 461/680 valori diversi, mediana 7e-4 relativa). Prima delle ripetizioni fissare le soglie per IQM e il criterio (es. piattaforma dentro la dispersione di ≥3 corse CLI), e provare `--random-seed`; C11 per recon-all e LST-AI ancora da fare | docs, paper | A | prima delle prove su alfa-2 |
