# Bug noti

Registro dei bug trovati durante sviluppo e prove (dettaglio e storia nelle righe `#` di `docs/piano-alfa.md`,
misure in `docs/registro-test-alfa.md`). Si spunta solo ciò che è corretto **e** verificato; "in sviluppo" vuol
dire corretto sul ramo ma non ancora rilasciato. Niente dati clinici né indirizzi del cluster.

Ultimo aggiornamento: 2026-12-27.

## Aperti

- [ ] **#62 Worker morto per OOM: stato del job e rilanci.** Con `memory.oom.group=1` il kernel uccide tutto il
  container, compreso il worker: il job resta RUNNING fino alla scadenza della lease (300 s), il motivo è
  "Lease expired: worker unreachable" e il job torna in coda con le stesse risorse fino a 3 volte. KEDA non conta
  i RUNNING, quindi non crea sostituti. Visto con recon-all 8.1 (picco di `mri_synthseg` ~26 GiB). *Corretto in
  sviluppo per alfa-2*, rivisto e corretto dopo la revisione; non provato sul cluster (OOM provato in Docker: figlio ucciso → ERROR "Out of memory"; worker ucciso →
  rapporto al riavvio).
- [ ] **#65 Deploy Kubernetes.** `imagePullPolicy: Always` negli ScaledJob (pod in ImagePullBackOff se Harbor è
  fermo); `freesurfer-keda` con 16 GiB; i nodi FreeSurfer non bastano con un disco immagini da ~52 GB (immagine
  ~41 GB su containerd: servono `discard_unpacked_layers` o > 75 GB); registry di Harbor su PVC RWO di un solo
  nodo. *In sviluppo per alfa-2 (la parte sui nodi è dell'amministratore).*
- [ ] **#66 Memoria massima per job non misurata.** Prometheus a 30 s non vede i picchi brevi: serve
  `memory.peak` del cgroup nel log e nella provenienza. *In sviluppo per alfa-2.*
- [ ] **#67 Versione del tool `unknown` nei derivati.** `GeneratedBy.Version` = `unknown` e `toolVersion` nullo
  in ~metà dei job MRIQC (probabile timeout di 10 s di `mriqc --version` su nodo carico); il primo valore non
  viene più corretto e salta il controllo di versione. Mancano anche README, `Authors` e l'immagine
  (`GeneratedBy.Container`) nel derivato. *In sviluppo per alfa-2.*
- [ ] **MRIQC senza manifest approvato non limitava CPU e memoria**: con manifest approvato (il caso delle prove)
  gira il runner generico e `--nprocs`/`--omp-nthreads`/`--mem-gb` arrivano a MRIQC; senza approvazione girava
  `hive_worker/mriqc.py`, la cui riga di comando non li passava (MRIQC si dimensionava sul nodo). *Corretto in
  sviluppo per alfa-2* (limiti dal cgroup). Nota: `mem_gb` automatico è il 90% del limite, non della richiesta.
- [ ] **Il tool può leggere il segreto del worker** (preesistente, dalla revisione di sicurezza di alfa-2): il tool
  gira con lo stesso uid del worker e poteva leggere `WORKER_SECRET` da `/proc/<pid del worker>/environ`.
  *Corretto in sviluppo per alfa-2*: il worker si rende non "dumpable" (ambiente e memoria illeggibili ai tool,
  provato in un contenitore non root) e negli ScaledJob il segreto arriva come file cancellato prima dei tool
  (`WORKER_SECRET_FILE`). I Deployment push e i compose lo tengono ancora nell'ambiente, coperto dal primo
  rimedio. Resta: il job token in `job.json` è leggibile dal tool.
- [ ] **#68 Righe perse nel log del job**: un PUT di solo log che falliva per rete o 5xx veniva scartato e la
  posizione avanzava comunque (in C11 a un job su 10 manca la riga finale di MRIQC; che sia questa la causa di C11
  non è verificato). *Corretto in sviluppo per alfa-2* (ritentativi, poi coda fino allo stato finale).
- [ ] **#64 Lancio dei batch lento**: 170 sessioni in 69 s.
- [ ] **#44 `getBatchStatus` dopo una revoca** restituiva ancora etichetta e percorso dei target. Già corretto in
  `6d1941a` (2026-12-24, quindi anche in alfa-1): verificato il 2026-12-26 con `test_launch_access.py`.
- [ ] **#52 Revisione di sicurezza: rilievi medi e bassi**. Ricontrollati il 2026-12-26 (codice; M1 anche con i
  test): corretti M1 (header NIfTI con pixdim o affine non finiti, `bc7f5fd`), M2 (`participants.tsv` con numeri non
  finiti o celle enormi), M3 (sidecar con limite di 1 MiB; dell'immagine si leggono solo i 540 byte dell'header), B1
  (niente percorso del server nell'errore), B2 (item filtrato), B4 (claim atomico sulla promozione). **Resta B3**:
  `ProtocolName` e `SeriesDescription`, testo libero, sono fra i metadati ricercabili.
- [ ] **#56 Resti di sicurezza di bids_hive**. *Corretti in sviluppo per alfa-2*: (a) senza più READ sulla cartella il
  titolo del job non ripete soggetto, sessione o nome; (b) il nome di una variante che differisce solo per le
  maiuscole si dice solo a chi può scriverla; (d) le sottocartelle di sola lettura sotto la pipeline non si scrivono
  (era già così, ora c'è il test). Resta leggibile al creatore il log del job dopo una revoca.
- [ ] **#60 Viewer, minori** (avviso sovrascritto al terzo pannello, voce di menu non attiva dopo il
  ricaricamento).
- [ ] **#61 Viewer, etichette di orientamento sovrapposte alle immagini**, con interruttore per nasconderle.
  *Corretto in sviluppo, da rilasciare*; dalla prova del ricercatore restano: tasto `L` che sulla pagina
  dell'item è di NiiVue, nome del pulsante `A·R` poco chiaro, scelta non ricordata al ricaricamento.
- [ ] **#31 LUT FreeSurfer nel bundle**: licenza verificata e LUT ridotta alle etichette di FreeSurfer, con file di
  licenza e avviso nel bundle (`docs/pulizia-alfa2.md`, A7). Resta da incollare il testo della Parte B della FreeSurfer
  Software License prima di pubblicare.

- [ ] **Etichette nei job dopo una revoca, residuo**: dal 2026-12-26 `hide_job_labels` toglie soggetto e sessione dal
  titolo dei job per chi ha perso il READ, ma non dal log del job (che può contenere percorsi con le etichette) né dalle
  notifiche live di `girder_jobs` a job in corso.
- [ ] **`ancestor_unit` in `bids.py` senza chiamanti di produzione** dopo la rimozione delle route Celery: usato solo
  dai test; da togliere nella pulizia successiva.

- [ ] **Job token leggibile dal tool**: il marker `job.json` (0600) ha lo stesso uid del tool. Un tool compromesso può
  usare il token fino a fine job (stessi dati che ha già). Chiuderlo: uid separato per i tool.
- [ ] **Chiave apt di NodeSource senza impronta fissata** nel `Dockerfile` (fiducia sulla sola HTTPS); da fissare con
  lo sha256 come per tini.

- [ ] **#72 CLI e batch**: `run <dataset>` stampa solo id di cartella; `job <batch_id>` dà 400; manca `girder-bids cancel`.
- [ ] **#75 Derivati del validator**: `.log` con codici ANSI; "limit unknown" nel picco di memoria fuori da un
  cgroup con limite. (Il `README` che citava un `Container` assente è corretto.)
- [ ] **#76 Client, minori**: `h.datasets()` elenca anche i derivati senza percorso e `Dataset` non ha `.name`;
  `download-derivatives` senza risultati esce con 0; `tools mriqc` stampa la firma Python.

- [x] **#77 Viewer: rotazione del 3D a scatti** (segnalato dall'utente, 2026-12-27; anche con il solo volume, peggio
  con le superfici). Diagnosi del 2026-12-27, su una pagina di prova con lo stesso NiiVue 0.65 e dati sintetici (non
  sull'app reale): NiiVue ridisegna la scena 4 volte per ogni `mousemove` durante il trascinamento, e ogni disegno è
  sincrono (`gl.finish`). Fotogramma: volume 2x2 ~6 ms, solo 3D ~11 ms, 4 superfici ~17-21 ms; per evento ×4 =
  24-82 ms (12-42 fps). GPU integrata AMD, dpr 1,5, MSAA attivo. Correzione proposta, da decidere: un solo disegno per
  fotogramma durante il trascinamento (`requestAnimationFrame` in `LayerView.js`), poi se serve qualità ridotta durante
  la rotazione, `forceDevicePixelRatio` 1, niente MSAA. **Applicata la prima** (decisione dell'utente,
  2026-12-27): `utils/drawing.js` `coalesceDraws`, con test; verificata dall'utente nell'app reale: rotazione fluida (2026-12-27).

- [ ] **#78 `job --wait` con la sessione cancellata**: esce con `400 Invalid folder id` invece di dire che il job è
  stato annullato o che la sessione non c'è più (prova del ricercatore, 2026-12-27).

- [ ] **#84 Processi zombie dopo l'annullamento** nel container del worker (il worker è PID 1 e non raccoglie i nipoti);
  da valutare un init (`tini`) nelle immagini dei tool, attenzione a `memory.oom.group` e al marker `job.json`.
- [ ] **#85 Minori della prova MRIQC**: "limit unknown" accanto al picco fuori da un cgroup con limite; l'avviso
  "MRI QC completed!" non dice quale sessione.

- [ ] **#86 FreeSurfer da web senza FLAIR né più T1w**: il form offre un solo T1w e un T2w (`DiademaPanel.js:427`);
  FLAIR e più T1w si passano solo da Python. Trovato da guide-replicator il 2026-12-27; la guida lo dice.
- [ ] **#87 `h.<tool>.usage()` stampa `h.mriqc.mriqc(...)`** invece di `h.mriqc.run(...)`, che è il metodo documentato.
- [ ] **#88 Motivo d'attesa impreciso con più worker**: un worker piccolo o con un manifest vecchio scrive "Waiting
  for a worker with at least N GiB" o "differs from the approved one" anche se il worker adatto è solo occupato
  (`pull_jobs._eligible`, `_fits`). Accettato per l'alfa (revisione del 2026-12-27).
- [ ] **#90 NIfTI `.nii.gz` troncato non rilevato**: un file gzip tagliato a metà passa sia il controllo di struttura di
  bids_import sia il bids-validator (test D5 sul cluster, 2026-12-27); l'errore emerge solo quando un tool apre il file.
  Possibile correzione: leggere la coda gzip (CRC e lunghezza) all'indicizzazione o nel controllo dello staging.
- [ ] **#91 Token di sessione nel log di MongoDB**: il log "Slow query" di `mongod` su `girder.token` riporta il filtro
  `_id`, cioè il token in chiaro (S5 ripetuto sul cluster il 2026-12-27: 1 riga all'avvio). Rimedio proposto: soglia
  delle query lente alta o `slowOpSampleRate=0` nella configurazione di `mongod` (cluster e stack Compose); richiede
  un riavvio di MongoDB, quindi dopo le prove C in corso.

## Corretti

- [x] **#94 Secret dei worker in chiaro**: `GET bids_hive/settings` li restituiva tutti. Ora solo `hasSecret`; il nuovo
  secret compare una volta nella risposta della PUT che lo genera. In sviluppo. Resta `GET system/setting` del core
  (solo admin), che restituisce il setting intero.
- [x] **#93 "Cancel batch" annullava i run successivi**: annullava il job attivo di ogni sessione, anche se rilanciata
  dopo il batch (anche da un altro utente). Ora solo se il job attivo è quello registrato nel target del batch
  (`jobId`); le altre sono saltate come "not part of this batch". Anche l'update di `_cancel_session_job` filtra su
  `job_id`, e lo stato del batch per le sessioni rilanciate viene dal job del batch (un batch vecchio risulta `done`).
- [x] **#92 Cursore collegato specchiato fra soggetti con orientamento diverso** (prova del ricercatore sull'app nuova,
  2026-12-27): con pannelli di soggetti diversi la posizione si riportava come frazione degli indici voxel, quindi un
  `T1.mgz` (LIA) accanto a una T1w RAS specchiava destra e sinistra e scambiava gli assi. Riguardava anche il viewer di
  nifti_viewer. Corretto: `utils/panels.js` calcola la frazione sulla scatola RAS del volume (test LIA contro RAS).
- [x] **#89 Token di sessione nei log di accesso di Girder** (S5 sul cluster, 2026-12-27): il log del pod girder
  contiene il token in chiaro in `GET /?girderToken=…` (ritorno dall'OAuth della UI classica, anche come Referer della
  richiesta successiva) e in `WebSocket /notifications/me?token=…` (notifiche del core, loggate da uvicorn); compare anche
  il `code` del callback Keycloak (monouso, rischio minore). Chi legge i log del namespace può riusare una sessione
  valida. Rimedi: `oauth.token_in_redirect` falso (già previsto per l'app nuova) e un filtro dei log di accesso che
  tolga i valori della query (cherrypy e uvicorn), o i log di accesso spenti in produzione. Nel log di mongodb una
  stringa di 64 caratteri: è il token nel log delle query lente, ora #91.
  Corretto: `bids_hive/girder_bids_hive/log_redact.py` redige i valori di quei parametri in ogni record di log del
  processo Girder (cherrypy, uvicorn, notifiche); l'nginx di `deploy/full` registra il percorso senza query né Referer.
  Verificato sul cluster (2026-12-27, immagine da ea408a7): `token=` e `apiKey=` compaiono come `[redacted]`, 0 in
  chiaro; S5 senza FAIL su girder.
  Resta: il log dell'Ingress controller del cluster (configurazione del cluster, fuori dal repository) e i log già
  scritti prima della correzione (token di sessione, scadono).
- [x] **#80 Motivo della coda poco visibile**: ora in `girder-bids job` (testo e `--json`), nel timeout di `wait` e
  nel pannello della sessione (solo per chi ha lanciato o un admin).
- [x] **#81 Avviso del job annullato che resta** ("22.0% MRIQC running"): era la notifica di progresso di Girder, che
  cancel e reaper non aggiornavano; il server la chiude quando il job finisce.
- [x] **#82 `run.download()` senza README del derivato**.
- [x] **#83 Provenienza senza i valori effettivi di `nprocs` e `mem_gb`**: il worker li manda in `results.resources`
  (serve l'immagine del worker ricostruita).
- [x] **#79 Manifest non approvato poco visibile** (utente, 2026-12-27): la pagina Workers ora fa Test da sola sui worker
  salvati e abilitati ed evidenzia in giallo un manifest offerto diverso da quello approvato, con il pulsante Approve; il
  job in coda dice "The worker's manifest for '<tool>' is not the approved one…". Non provato nel browser.

- [x] **#70 Job in coda senza motivo**: se nessun worker abilitato offre il tool, il progresso del job lo dice
  (b2, test di dispatch).
- [x] **#71 La web contava i job in coda come "running"**: "M queued" a parte sul dataset, "Queued…" sul pulsante
  (b2, test JS del riepilogo).
- [x] **#73 `job --wait` su un job in coda**: il timeout dice che è ancora in coda (b2).
- [x] **#74 Messaggi da Python nella CLI** e doppio punto: la CLI mostra i comandi CLI (b2).
- [x] **#63 Client: `Batch.wait` si fermava al primo 5xx** (riavvio di MongoDB durante C2). Ora ritenta le sole
  letture con attesa crescente, rispetta `timeout`, non perde l'elenco dei falliti; i 4xx escono subito.
  Corretto in sviluppo e rivisto (girder-bids 1.0.0b2), da rilasciare con alfa-2.
- [x] **#53 Body JSON con Content-Type sbagliato** perdeva `dryRun` e lanciava job veri: corretto in `e253a36`.
- [x] **girder-bids: chiave API nella query string**: ora nel corpo della richiesta (`f543378`).

- [x] **#51 Nessun linter nei web client**: ESLint (`lint-frontend.sh`, `tools/lint/`) con `no-undef` e
  `no-unused-vars`, eseguito prima della build e dal code-reviewer; la prima passata ha trovato 4 import o variabili
  inutilizzati, corretti. In sviluppo, da rilasciare con alfa-2.

## Incidenti operativi (non bug del codice)

- 2026-12-26: disk pressure su un nodo durante il pull di FreeSurfer, MongoDB sfrattato, Girder in 500 per ~1
  min, nessun job perso. Lezione nel README di `deploy/k8s` (nodi dedicati, spostare prima i servizi).
- 2026-12-26: registry di Harbor bloccato su un nodo in manutenzione, ~30 min di pull fermi (vedi #65).
