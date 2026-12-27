# Pulizia alfa-2 prima della pubblicazione (audit del 2026-12-26, sola lettura)

**Cosa fa il repo:** quattro plugin Girder 5 per gestire dataset BIDS di neuroimaging (caricamento, viewer, lancio di MRIQC/FreeSurfer/LST-AI su worker, login OAuth2), il worker, il client Python, i deploy e la guida. Carico assunto: pochi istituti, decine di utenti, batch di centinaia di sessioni, un solo processo Girder.

Legenda: T = taglia S/M/L; R = rischio di rompere (basso/medio/alto); AR = file ad alto rischio di CLAUDE.md.
Le righe di `bids_hive/` e `hive-worker/` possono spostarsi: un altro agente li sta modificando.

## A. Da fare per alfa-2

### Gruppo 1 - Cosa entra nel repo pubblico (nessun codice)
| # | Dove | Problema | Correzione | T | R | AR |
|---|---|---|---|---|---|---|
| A1 | storia git | Il repo di lavoro ha storia e documenti interni. | Repo nuovo con un solo commit iniziale costruito da un elenco di percorsi ammessi (trame-app e registri fuori). Scansione segreti sul risultato. | M | basso | no |
| A2 | `docs/` (`piano-alfa`, `registro-test-alfa`, `registro-deploy-k8s`, `lezioni-worker`, `bug-noti`, `alfa2-oom-e-memoria`, `studio-ottimizzazione-worker`, `federazione-*`, `caso-studio-*`, `frontend-da-portare`, `suite-test-alfa`, `deploy-test`, `build-nel-cluster`, `valutazione-keda`) | Diario interno: note sul cluster, problemi di sicurezza aperti, piani di ricerca. | Non pubblicare. Tenere `aggiungere-un-worker.md` e `requisiti-cluster-k8s.md` (citati da guida e README; rileggere il secondo prima). Bug utili agli utenti -> issue. | S | basso | no |
| A3 | `guide/content/developer/add-a-tool.md:36`, `deploy/k8s/README.md:336`, `bids_hive/girder_bids_hive/cohort.py:10` | Rimandano a `lezioni-worker.md` e `piano-alfa.md`, che non ci saranno. | Togliere i rimandi (dopo A2). Cercarli con grep: mkdocs non vede i percorsi scritti come testo. | S | basso | no |
| A4 | `guide/content/_coverage.md` (es. riga 28) | Registro interno di validazione dentro la guida (ambiente di prova, date). | Spostarlo fuori da `guide/content/` o escluderlo; aggiornare le istruzioni di guide-writer. | S | basso | no |
| A5 | `deploy/k8s/jobs/{b1-validate,c11-cli,client-run,d1-disk,d1-verify}/`, `deploy/k8s/tools/*.py` (non tracciati) | Script delle campagne di prova (C1..C11, D1). | Non committarli nel repo pubblico. `jobs/openneuro-import/` (tracciato): tenerlo solo se voluto come esempio. | S | basso | no |
| A6 | `CLAUDE.md` | Parla di agenti, piano interno e file che non ci saranno. | Decisione dell'utente: non pubblicarlo, o ridurlo alle convenzioni di sviluppo. | S | basso | no |

### Gruppo 2 - Licenze, versioni, metadati
| # | Dove | Problema | Correzione | T | R | AR |
|---|---|---|---|---|---|---|
| A7 | `nifti_viewer/girder_nifti_viewer/web_client/constants/FreeSurferColorLUT.json` | #31, ancora aperto: LUT di FreeSurfer distribuita senza aver verificato la licenza. **Blocca la pubblicazione.** | Leggere la licenza FreeSurfer e aggiungere l'avviso richiesto; se non consente, togliere il file (l'utente può caricare la LUT). | S-M | medio | no |
| A8 | radice (manca `NOTICE`); `oauth2/setup.py:9-10` (autore Kitware) | Codice derivato da Girder/Kitware, immagini basate su FreeSurfer, LST-AI, MRIQC, libreria niivue: nessuna attribuzione. | `NOTICE` breve con origini e licenze. Verificare l'origine di nifti_viewer. | S | basso | no |
| A9 | `README.md` (tabella versioni), `CLAUDE.md` ("Versions") | Dicono b1; i pyproject di bids_hive, client e hive-worker sono b2. | Allineare. | S | basso | no |
| A10 | `nifti_viewer/.../web_client/package.json:3` (`1.1.0-beta.1`) contro `pyproject.toml:7` (`1.1.0b2`) | Versioni non allineate. | `1.1.0-beta.2` e lockfile. | S | basso | no |
| A11 | `*/CHANGELOG.md` | Sezioni `[Unreleased]`. | Chiuderle con la versione alfa-2. | S | basso | no |
| A12 | `hive-worker/pyproject.toml` (description), `Dockerfile:2-4` | Descrizioni vecchie ("Worker pull DIADEMA (opzione B)"; l'elenco dei plugin salta bids_import). | Riscrivere. | S | basso | no |
| A13 | `bids_hive/pyproject.toml:13`, `nifti_viewer/pyproject.toml:13`, `Dockerfile:11` | Email personale del maintainer. | Decisione dell'utente: tenerla o usare un indirizzo di progetto. | S | basso | no |

### Gruppo 3 - Avanzi di sviluppo (compose, start-dev.sh, Dockerfile radice)
| # | Dove | Problema | Correzione | T | R | AR |
|---|---|---|---|---|---|---|
| A14 | `start-dev.sh`, `docker-compose.yml:147` | Il compose usa solo il caso `worker`; `girder` e `all` non servono più. | Ridurre lo script al comando celery (o metterlo nel compose). Se si cancella, portare nel compose `GIRDER_API_URL`, `CELERY_BROKER_HEARTBEAT=0`, `CELERY_WORKER_CANCEL_LONG_RUNNING_TASKS_ON_CONNECTION_LOSS`. | S | medio | no (tocca invarianti del worker) |
| A15 | `bids_hive/README.md:232-248` | Istruzioni "Sviluppo" con `pip install -e` e `bash start-dev.sh`: non sono quelle vere. | Rimandare al README radice. | S | basso | no |
| A16 | `docker-compose.yml:103` | Mount `./oauth2:/girder/oauth2`: nessun altro lo usa. | Toglierlo, avviare lo stack e provare il login. | S | basso | no |
| A17 | `Dockerfile:41-45` | `tini` scaricato senza checksum; `curl \| bash` per Node. | sha256 di tini (il percorso `/sbin/tini` resta); Node da repo apt con chiave. | S | basso | no |
| A18 | `docker-compose.yml:29,45,59,109` | Commenti "solo localhost in produzione" in un compose di sviluppo; la 8080 è aperta alla rete e RabbitMQ ha credenziali di default. | Commento corretto e riga nel README: "solo sviluppo". | S | basso | no |
| A19 | `nifti_viewer/pyproject.toml:3` | `setuptools_scm` richiesto in build ma la versione è fissa. | Togliere. | S | basso | no |
| A20 | `ARCHITECTURE.md:1-3` | Il documento si presenta come "DIADEMA". | Titolo BIDS Hive. Nomi interni invariati (vedi C). | S | basso | no |

### Gruppo 4 - Lint e codice morto (21 rilievi ruff; ESLint pulito)
| # | Dove | Problema | Correzione | T | R | AR |
|---|---|---|---|---|---|---|
| A21 | `bids_hive/girder_bids_hive/__init__.py:35`, `rest.py:683` | Import di `settings` per effetto collaterale segnalato da ruff. In `__init__.py` il `noqa` è sulla riga sbagliata. | `# noqa: F401` sulla riga del nome importato. **Non togliere.** | S | basso | sì |
| A22 | `nifti_viewer/girder_nifti_viewer/__init__.py:3,202` | `import io` e `image_size_bytes` inutili (con il try attorno). | Cancellare; resta `meta["imageSize"] = dims`. | S | basso | no |
| A23 | test di bids_hive, nifti_viewer, client, hive-worker; `deploy/k8s/jobs/c11-cli/c11_run.py:8` | Import e variabili inutilizzate. | `ruff --fix`, a mano le variabili. In `test_security_p0s.py:104` e `test_pull_dispatch.py:338` controllare che non manchi un assert; `test_manifest_tools.py:26` importa `rest` forse apposta. | S | basso | no |
| A24 | `bids_hive/.../views/paramForm.js` `diffFromDefaults`, `views/status.js` `isActive` | Definite e mai usate (una sola occorrenza nell'albero; ricontrollare con grep). | Cancellare. | S | basso | no |
| A25 | `girder-bids-client/girder_bids/errors.py:116`, `tests/test_cli.py:217-218` | #34: riconosce "one modality at a time", messaggio che il server non manda più. | Cancellare ramo e test. | S | basso | no |

### Gruppo 5 - Compatibilità Celery mai servita a un utente pubblico (commit a parte)
Chi installa per la prima volta non ha job Celery vecchi. Né `hive-worker` né il client chiamano le route `processing`. **Condizione:** verificare sul DB di dev e cluster che non ci siano job Celery aperti.
| # | Dove | Problema | Correzione | T | R | AR |
|---|---|---|---|---|---|---|
| A26 | `rest.py:1721,1730` (`PUT processing` item e sessione), `_propagate_item_status_to_session` e helper solo loro | Scrivono lo stato con campi liberi dal client; servono solo ai job Celery. | Cancellare route, helper senza chiamanti e test; aggiornare CLAUDE.md (dice che i worker le usano ancora). Tenere `_propagate_session_status_to_items` se la usa il sync dei job. | M | alto | **sì** |
| A27 | `rest.py:1715,1722` e `1974-2160` (`forceJobCancelled`, `cleanupStuckJobs`) | Scrivono lo status direttamente in Mongo, contro la regola del progetto. | Cancellare. | S | medio | **sì** |
| A28 | `bids_hive/girder_bids_hive/__init__.py:81-83` | Alias `/diadema_pipeline` (#22, "voluto"). | Toglierlo solo se tutti i worker registrati hanno immagini nuove; altrimenti lasciare. | S | medio | sì |

Se non c'è tempo per provarlo, rimandare il gruppo 5: non blocca la pubblicazione.

### Gruppo 6 - Bug e sicurezza ancora aperti
Da `docs/bug-noti.md`, senza ripeterli:
- Corretti "in sviluppo", da verificare sul cluster prima del tag: #62, #65, #66, #67, #68, MRIQC senza limiti, segreto del worker leggibile dal tool.
- Ancora aperti: #64, #60, #61 (restano dettagli), #31 (A7); job token in `job.json` leggibile dal tool (dichiararlo nella documentazione di sicurezza).

| # | Dove | Problema | Correzione | T | R | AR |
|---|---|---|---|---|---|---|
| A29 | `docs/bug-noti.md`, voce #52 | Registro indietro: oltre a M1, dal codice risultano gestiti M2 (`bids_import/.../participants.py:76-77,94,110`) e il limite sidecar di M3 (`nifti_viewer/__init__.py:311-321`). #46 risulta fatto (`lstai.yaml:108`). | Aggiornare. Restano da verificare la copia del NIfTI intero su disco e B1-B4. | S | basso | no |
| A30 | piano §7 #56 (`rest.py`) | Resti di sicurezza: titolo del job leggibile dopo revoca, nome di variante rivelato a chi ha sola READ, ACL delle sottocartelle non controllata in upload. | Correggere o dichiarare. | M | medio | sì |

## B. Da rimandare
- **Dividere `rest.py` (~3070 righe):** fa lancio, batch, upload dei derivati, risultati, propagazione. Costo L: file più delicato e ~30 moduli di test. Dopo il gruppo 5, che lo accorcia.
- **`LayerView.js` (~1570 righe), `DiademaPanel.js` (~930):** pochi test sulle viste, serve prova in browser. L.
- **Doppioni di F4 (#45):** validazione variante, regex versione, `targets._kwargs`. M, insieme a rest.py.
- **`deploy/testing` e `deploy/full` quasi uguali:** unirli con override. M, rischio sul TLS.
- **Viewer #30** (due cache, base scaricata due volte). M.
- **Lingua:** README di plugin e deploy in italiano, guida in inglese. Tradurre i README: M. I commenti restano in italiano.
- **CI** (lint e test a ogni PR) sul repo pubblico: M, subito dopo la pubblicazione.

## C. Da NON toccare
- Nomi storici: job type `diadema_*`, campo `diadema`, impostazioni `diadema.*`, handler `diadema_pull`, env `DIADEMA_*`, nomi dei servizi, entry point `bids_hive_tasks`, header `X-Diadema-Worker-Secret`.
- `worker_entry.py` e le sue invarianti; RabbitMQ/Celery per le code di Girder.
- `oauth2/girder_oauth/providers`; la coppia `setup.py`/`pyproject.toml` di oauth2.
- Chiave `voxel_volume` (nifti_viewer `__init__.py:192,280`): "legacy" ma indicizzata nella ricerca e presente sui dati caricati.
- Gestione dei risultati senza variante (`targets.py` `LEGACY`, `rest.py` `_legacy_results`): protegge da sovrascritture.
- `WORKER_SECRET` da ambiente (usato da compose e Deployment push).
- Gli `shortcut:` sotto. `.gitignore` di 411 righe: brutto, innocuo.

## Segreti, IP, nomi (file tracciati e non tracciati non ignorati; esclusi percorsi vietati, trame-app, provider, lockfile, binari)
- Chiavi private, token noti, password letterali: **nessuna trovata** (le corrispondenze sono variabili, segnaposto `.env.example`, nomi di campi). Scansione a espressioni regolari, non ho aperto ogni riga.
- IP: nessun indirizzo pubblico o di un cluster riconoscibile. Solo CIDR standard (10.42, 10.244), reti private nelle NetworkPolicy, indirizzi da documentazione (192.0.2.x, 203.0.113.x), esempi nei test (`test_pull_memory.py:240`, `test_pull_push.py:121`, `test_pull_mode.py:156`).
- Host: `*.neurogirder.internal` (nome di fantasia) in `deploy/k8s/`, guida e docs; `harbor.lan`, `reg.lan` nei test. Accettabile.
- Istituzioni: nessun nome trovato. Percorsi sotto /home: solo utenti interni ai container, nessun percorso personale.
- Email: solo il maintainer (A13), Kitware, `example.*` e fixture di test.
- Immagini della guida: guardate 4 su 5, dati sintetici o MNI, utente `devtester`. `user-launch-form.jpg` non guardata; metadati EXIF non controllati.

## Debito `shortcut:` / `ponytail:`
- `bids_hive/__init__.py:82`: alias `/diadema_pipeline`, senza scadenza. Quando: nessun worker lo chiama.
- `bids_hive/cohort.py:216`: `is_unit` per soggetto. Quando: coorte lenta.
- `bids_hive/pull_jobs.py:394`: cache del setting per processo. Quando: più processi.
- `bids_hive/pull_jobs.py:591`: nessun rate limit. `no-trigger`
- `bids_hive/pull_jobs.py:630`: coda solo admin. Quando: KEDA (credenziale dedicata). Verificare se superato.
- `bids_hive/qc_sources.py:25`: 2000 casi per insieme. Quando: oltre, filtri.
- `CohortView.js:416`: scarica fino a 20000 righe. Quando: se pesa.
- `bids_import/check.py:15`: `.bidsignore` ignorato. Quando: bids-validator del worker.
- `bids_import/participants.py:25`: K=1, nessuna protezione celle piccole. Quando: indice visibile senza READ.
- `bids_import/rest.py:30`: limite 200 GiB fisso. Quando: dataset così grandi.
- `bids_import/rest.py:283`: senza heartbeat. Quando: promozioni molto lente.
- `freesurfer-keda/scaledjob.yaml:73`, `lstai-keda:70`, `mriqc-keda:62`, `mriqc/worker.yaml:40`: root scrivibile. Quando: dopo la prova read-only.
- `openneuro_import.py:21`: tetto 6 GB. Quando: caricamento a lotti.
- `mount.py:216`: una richiesta per item. `no-trigger`
- `upload.py:17`: confronto per orario. Quando: orologi sfasati o `cp -p` (sha512 sul server).
- `hive_worker/__init__.py:642`: un solo tentativo, resta la lease. `no-trigger`
- `hive_worker/__init__.py:653`: una `/tmp` per worker. Quando: due worker senza container (flock).
- `layers.js:6`: LUT fino a 16383. Quando: atlanti più alti.
- `render.js:71`: metodo interno di niivue 0.65. Quando: aggiornamento di niivue.
- `SubjectPicker.js:14`: MAX_SKIP 50. `no-trigger`
- `oauth2/rest.py:42`: confronto del solo host. Quando: porte diverse.

24 righe, 4 senza condizione.

## Non controllato
Nessun test eseguito (sola lettura). Non ho riletto riga per riga `rest.py`, i viewer, il client e i deploy: sui bug mi appoggio alle revisioni già fatte e ai registri. Un comando di letture è stato **bloccato dal controllo dei permessi (auto mode, "Unauthorized Access")** e non l'ho ritentato: grep di `diffFromDefaults`/`isActive`, testa di `nifti_viewer/README.md` e della LUT JSON, grep dei default nei compose e `.env.example`, teste di `client-run`, dei README in `deploy/k8s/jobs/` e di `registro-test-alfa`, `caso-studio-mcp`, `federazione-valutazione`. A5, A7 e A24 vanno confermati su quei punti.

## Decisioni dell'utente (2026-12-26)

1. **Gruppo 5: eliminare tutto** in alfa-2 (A26 `PUT processing` item e sessione con gli helper solo loro, A27
   `forceJobCancelled` e `cleanupStuckJobs`, A28 alias `/diadema_pipeline`), dopo aver verificato che non restino job
   Celery aperti in sviluppo e sul cluster e che i worker registrati usino le immagini nuove.
2. **`CLAUDE.md` non si pubblica.**
3. **Email del maintainer: resta** quella attuale nei `pyproject.toml` e nel `Dockerfile`.
4. **Da `docs/` nel repo pubblico entra solo `aggiungere-un-worker.md`** (non `requisiti-cluster-k8s.md`); il resto di
   `docs/` resta nel repo privato.

## A7, licenza della LUT di FreeSurfer (verifica del 2026-12-26, non è un parere legale)

`FreeSurferColorLUT.txt` è distribuita con FreeSurfer sotto la *FreeSurfer Software License Agreement* v1.0
(febbraio 2011, The General Hospital Corporation), Parte B: consente uso, riproduzione, opere derivate e
distribuzione, anche dentro programmi proprietari, senza clausola non commerciale e senza copyleft. Obblighi:
includere i termini della Parte B in ogni copia e nella documentazione, preceduti dalla frase "All or portions of
this licensed product have been obtained under license from The General Hospital Corporation…"; mantenere gli
avvisi; marcare la versione modificata (la conversione in JSON lo è); non usare nomi o marchi di MGH per
promuovere. Una violazione revoca i diritti in automatico. La LUT contiene sezioni che citano altre fonti (SUIT,
FastSurfer, HypVINN, SAMSEG-CHARM, FSL-FAST) non coperte da quella licenza. Fonti:
https://surfer.nmr.mgh.harvard.edu/fswiki/FreeSurferSoftwareLicense , https://github.com/freesurfer/freesurfer/blob/dev/LICENSE.txt

**A7 applicata (opzione A, decisione dell'utente del 2026-12-26):** dal JSON della LUT tolte le 75 etichette delle
sezioni che citano altre fonti (601-632, 901-931, 951-952, 961-984, 5024-5027; restano 1729 voci), aggiunto
`web_client/public/FreeSurferColorLUT.LICENSE.txt` (copiato in `dist/` dalla build) e un commento legale in testa al
bundle. **Prima della pubblicazione l'utente incolla nel file, alla lettera, la frase della Parte B §1(b) e il testo
della Parte B** (non riprodotti qui). Etichette tolte: il viewer le mostra senza nome e colore della LUT incorporata;
l'utente può caricare la propria LUT.
