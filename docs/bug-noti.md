# Bug noti

Registro dei bug trovati durante sviluppo e prove (dettaglio e storia nelle righe `#` di `docs/piano-alfa.md`,
misure in `docs/registro-test-alfa.md`). Si spunta solo ciò che è corretto **e** verificato; "in sviluppo" vuol
dire corretto sul ramo ma non ancora rilasciato. Niente dati clinici né indirizzi del cluster.

Ultimo aggiornamento: 2026-12-30.

## Aperti

- [ ] **#99 (in sviluppo: keep-alive di uvicorn 120 s) Un 502 del proxy su un upload fa fallire il job intero** (recon-all sul cluster, 2026-12-30): calcolo
  riuscito (1,9 h), poi un POST `derivative` riceve 502 da Traefik e non arriva a Girder (nessun riavvio, nessuna
  risposta non-200 nei suoi log); il worker non ritenta e il job fallisce, senza cartella del soggetto da riusare.
  Causa probabile, non verificata: uvicorn chiude le connessioni ferme dopo 5 s (default) mentre Traefik le riusa
  fino a 90 s. Correzioni proposte: `--timeout-keep-alive` di uvicorn sopra l'attesa di Traefik; ritentare gli
  upload su 502/503/504 dopo aver verificato che non nascano file doppi.
- [ ] **#100 (corretto nel ramo, da installare sul cluster: solo il suffisso BIDS) Maschera `*_FLAIR_roi.nii.gz` riconosciuta come FLAIR** (LST-AI in batch su ds004199, 2026-12-30): il
  riconoscimento della modalità non guarda l'ultimo suffisso, quindi 3 soggetti su 5 risultano ambigui e il batch li
  salta. Aggirato lanciando le sessioni con `flairFileId`. Vale per ogni tool, non solo LST-AI: anche `fs-synthseg`
  sulla T1w risultava ambiguo (aggirato con `imageFileId`). Miglioramento rimandato (2026-12-30): eccezioni per
  dataset (metadato sulla cartella, es. `map` di nomi non BIDS e `ignore`), da fare quando un dataset vero ne ha bisogno.

- [ ] **#62 Worker morto per OOM: stato del job e rilanci.** Con `memory.oom.group=1` il kernel uccide tutto il
  container, compreso il worker: il job resta RUNNING fino alla scadenza della lease (300 s), il motivo è
  "Lease expired: worker unreachable" e il job torna in coda con le stesse risorse fino a 3 volte. KEDA non conta
  i RUNNING, quindi non crea sostituti. Visto con recon-all 8.1 (picco di `mri_synthseg` ~26 GiB). *Corretto in
  sviluppo per alfa-2*, rivisto e corretto dopo la revisione; non provato sul cluster (OOM provato in Docker: figlio ucciso → ERROR "Out of memory"; worker ucciso →
  rapporto al riavvio).
- [ ] **#65b Deploy Kubernetes, nodi** (amministratore): i nodi FreeSurfer non bastano con un disco immagini da ~52 GB
  (immagine ~41 GB su containerd: servono `discard_unpacked_layers` o > 75 GB); il registry di Harbor è su un PVC RWO di
  un solo nodo.
- [ ] **Il tool può leggere il segreto del worker** (preesistente, dalla revisione di sicurezza di alfa-2): il tool
  gira con lo stesso uid del worker e poteva leggere `WORKER_SECRET` da `/proc/<pid del worker>/environ`.
  *Corretto in sviluppo per alfa-2*: il worker si rende non "dumpable" (ambiente e memoria illeggibili ai tool,
  provato in un contenitore non root) e negli ScaledJob il segreto arriva come file cancellato prima dei tool
  (`WORKER_SECRET_FILE`). I Deployment push e i compose lo tengono ancora nell'ambiente, coperto dal primo
  rimedio. Resta: il job token in `job.json` è leggibile dal tool.
- [ ] **#31 LUT FreeSurfer nel bundle**: licenza verificata e LUT ridotta alle etichette di FreeSurfer, con file di
  licenza e avviso nel bundle (`docs/pulizia-alfa2.md`, A7). Resta da incollare il testo della Parte B della FreeSurfer
  Software License prima di pubblicare.

- [x] **#77 Viewer: rotazione del 3D a scatti** (segnalato dall'utente, 2026-12-27; anche con il solo volume, peggio
  con le superfici). Diagnosi del 2026-12-27, su una pagina di prova con lo stesso NiiVue 0.65 e dati sintetici (non
  sull'app reale): NiiVue ridisegna la scena 4 volte per ogni `mousemove` durante il trascinamento, e ogni disegno è
  sincrono (`gl.finish`). Fotogramma: volume 2x2 ~6 ms, solo 3D ~11 ms, 4 superfici ~17-21 ms; per evento ×4 =
  24-82 ms (12-42 fps). GPU integrata AMD, dpr 1,5, MSAA attivo. Correzione proposta, da decidere: un solo disegno per
  fotogramma durante il trascinamento (`requestAnimationFrame` in `LayerView.js`), poi se serve qualità ridotta durante
  la rotazione, `forceDevicePixelRatio` 1, niente MSAA. **Applicata la prima** (decisione dell'utente,
  2026-12-27): `utils/drawing.js` `coalesceDraws`, con test; verificata dall'utente nell'app reale: rotazione fluida (2026-12-27).

- [ ] **#88 Motivo d'attesa impreciso con più worker**: un worker piccolo o con un manifest vecchio scrive "Waiting
  for a worker with at least N GiB" o "differs from the approved one" anche se il worker adatto è solo occupato
  (`pull_jobs._eligible`, `_fits`). Accettato per l'alfa (revisione del 2026-12-27).
- [ ] **#95 App nuova, prova sul Girder vero (researcher-tester, 2026-12-27)**. *Corretto nell'app `web/` il
  2026-12-27, con Girder finto*: (a) pagina "Visual QC (alpha)" con elenco, rassegna, creazione e gestione degli
  insiemi; (b) riepilogo del batch con numero di sessioni e parametri; (c) MRIQC disabilita le immagini che il manifest
  non accetta, col motivo; (d) niente avanzamento dopo l'annullo, messaggio "2 jobs cancelled; 1 skipped: …"; (e) lista
  job senza quelli di sistema, con dataset e sessione, filtri e maschera; (f) creare, rinominare e cancellare
  collezioni, cartelle e item; (g) etichette con il flag CLI, niente chiavi interne; (h) pannello di sessione accanto
  alla matrice; "Show log" ripiega sul log del job. **Restano**: (g) `--task-id`/`--run-id`/`--echo-id` non sono
  dichiarati in `mriqc.yaml` (serve il manifest, lato server); (h) "Show log" non riprovato sul Girder vero; l'ID del
  file nelle etichette delle immagini non è stato trovato nel codice (serve sapere in quale schermata).
- [ ] **#85b L'avviso "MRI QC completed!" non dice quale sessione**: il testo è in `DiademaPanel.js` (web client di
  bids_hive), non nel worker.

- [x] **#67 residuo (scelta, non bug: niente `Authors` per non esportare chi lancia, 2026-12-26): `dataset_description.json` dei derivati senza `Authors`** (facoltativo in BIDS, lato server).

- [ ] **Job token leggibile dal tool**: il marker `job.json` (0600) ha lo stesso uid del tool. Un tool compromesso può
  usare il token fino a fine job (stessi dati che ha già). Chiuderlo: uid separato per i tool.
  Valutato il 2026-12-27, rimandato: il worker non è root, quindi per cambiare uid gli servono `CAP_SETUID`/`SETGID`
  (contro `capabilities: drop` e `runAsNonRoot` di k8s e compose) o un helper setuid in ogni immagine. Piano: utente
  `tool` in ogni immagine; `Popen(user=..., group=...)`; cartella del job del worker 0700 con `input/`, `output/`,
  `work/` accessibili a un gruppo comune; volume dei soggetti di FreeSurfer con lo stesso gruppo; poi aggiornare i
  `securityContext` di `deploy/`.
- [ ] **Notifiche live con le etichette dopo una revoca** (residuo di #56): `girder_jobs` manda al creatore del job,
  mentre gira, le notifiche di stato (con il titolo), di log e di avanzamento senza ricontrollare il READ, e non offre
  un punto d'aggancio per filtrarle senza sostituire il suo modello. Servono un job ancora in corso e una revoca nel
  frattempo; `GET job` è già filtrato.
## Corretti

- [x] **#98 Batch "done" prima che i job siano chiusi** (C5, C6 sul cluster, 2026-12-27): la cartella passa a
  `completed` all'arrivo dei risultati, prima della fine del job. `GET batch/:id/status` ora dà `running` finché il job
  del batch è attivo. Corretto il 2026-12-29, commit da fare; da verificare sul cluster.
- [x] **#97 Cartella di variante vuota dopo l'annullamento** (C9 sul cluster, 2026-12-27): già corretto in a9d1621, il
  cluster girava 589987e. Corretto, da verificare sul cluster.
- [x] **#96 Nome della variante con i soli default** (deciso dall'utente): senza nome e con i parametri di default il
  run scrive in `derivatives/<tool>`, come la CLI; il suffisso solo per le varianti vere. Se `derivatives/<tool>` non è
  di BIDS Hive (es. caricata da CLI) o ha altri parametri, o esiste già solo la cartella con l'impronta dei default, si
  resta sull'impronta. Le cartelle esistenti non si spostano. Corretto il 2026-12-27, commit da fare.
- [x] **Cartella di derivato vuota dopo l'annullo** (researcher-tester, 2026-12-27): a job di sessione annullato o in
  errore la cartella creata al lancio, se senza file e non attesa da altri job attivi, si toglie. Corretto il 2026-12-27, commit da fare.
- [x] **Batch riagganciato senza variante risolta**: `GET bids_hive/batch/:id/status` restituisce `variant` (null:
  `derivatives/<tool>`) e il `code` dei bersagli saltati. L'uso nel client è da verificare da chi lo mantiene. Corretto il 2026-12-27, commit da fare.
- [x] **#90 NIfTI `.nii.gz` troncato non rilevato**: il controllo dello staging (e la promozione) avvisa con
  `CORRUPT_GZIP`: confronta la lunghezza in coda al gzip con quella dell'header NIfTI e solo se non torna decomprime
  tutto. Non vede un CRC errato a lunghezza giusta; non controlla `derivatives/`, `sourcedata/`, `code/`. Corretto il 2026-12-27, commit da fare.
- [x] **#86 FreeSurfer da web senza FLAIR né più T1w** (UI Backbone): T1w a scelta multipla e FLAIR (vuoto finché non
  lo si sceglie). Non provato nel browser. Corretto il 2026-12-27, commit da fare.
- [x] **#64 Lancio dei batch lento** (170 sessioni in 69 s sul cluster): nel batch le letture comuni alle sessioni
  (radice del dataset, antenati, manifest, file ereditati) si fanno una volta. Test sintetico in sviluppo, 170
  sessioni: 15,8 s e 28571 query prima, 7,7 s e 13955 dopo. Non rimisurato sul cluster. Corretto il 2026-12-27, commit da fare.
- [x] **#52 Revisione di sicurezza, rilievi medi e bassi**: M1-M3, B1, B2, B4 corretti prima (M1 `bc7f5fd`); B3:
  `ProtocolName` e `SeriesDescription` non sono più ricercabili (restano nei metadati per chi ha READ). Corretto il 2026-12-27, commit da fare.
- [x] **#56 Resti di sicurezza di bids_hive**: titolo, varianti e sottocartelle di sola lettura corretti prima; ora
  anche log e messaggio di avanzamento del job sono nascosti a chi ha perso il READ. Restano le notifiche live (sopra,
  fra gli aperti). Corretto il 2026-12-27, commit da fare.
- [x] **`ancestor_unit` senza chiamanti**: rimossa con i suoi test. Corretto il 2026-12-27, commit da fare.
- [x] **#60 Viewer, minori**: nel codice risultava già corretto (avvisi accumulati, voce di menu evidenziata al
  ricaricamento); test JS di nifti_viewer verdi, non riprovato nel browser. Verificato il 2026-12-27.
- [x] **#61 Viewer, lettere di orientamento**: nel codice risultava già corretto (pulsante "Labels", scelta ricordata,
  il suggerimento dice che il tasto `L` vale solo nel viewer); test JS verdi, non riprovato nel browser. Verificato il
  2026-12-27.
- [x] **#44 `getBatchStatus` dopo una revoca**: corretto in `6d1941a` (2026-12-24, quindi anche in alfa-1),
  verificato il 2026-12-26 con `test_launch_access.py`.
- [x] **#91 Token di sessione nel log di MongoDB**: il log "Slow query" di `mongod` su `girder.token` riportava il filtro
  `_id`, cioè il token in chiaro. Corretto con `--slowOpSampleRate 0` (cluster e i tre stack Compose): non dipende dalla
  durata, mentre una soglia `slowms` alta scriverebbe comunque le query rimaste ferme sul disco. Si perde il log delle
  query lente (riattivabile a caldo con `db.setProfilingLevel`), nessun dato. Verificato sul cluster (2026-12-27):
  `sampleRate` 0, 0 righe "Slow query" e 0 su `girder.token` dopo il riavvio. Gli stack Compose non sono stati riavviati.
- [x] **#65 Deploy Kubernetes, ScaledJob**: `imagePullPolicy: IfNotPresent` e `freesurfer-pull` con richiesta 24 GiB e
  limite 45 GiB (il manifest ne chiede 30). Verificato sugli ScaledJob del cluster (2026-12-27). La parte sui nodi è
  #65b.
- [x] **#66 Memoria massima per job non misurata.** Prometheus a 30 s non vede i picchi brevi: serve
  `memory.peak` del cgroup nel log e nella provenienza. *In sviluppo per alfa-2.*
  **2026-12-27**: verificato nel codice e in `test_oom.py`. La prova sul cluster la fa un altro agente.

- [x] **#67 Versione del tool `unknown` nei derivati.** `GeneratedBy.Version` = `unknown` e `toolVersion` nullo
  in ~metà dei job MRIQC (probabile timeout di 10 s di `mriqc --version` su nodo carico); il primo valore non
  viene più corretto e salta il controllo di versione. Mancano anche README, `Authors` e l'immagine
  (`GeneratedBy.Container`) nel derivato. *In sviluppo per alfa-2.*
  **2026-12-27**: verificato nel codice e nei test (timeout 120 s, ritentativo, `WORKER_TOOL_VERSION`; README e
  `GeneratedBy.Container` in `rest.py`, il secondo solo con `WORKER_IMAGE` sul worker). `Authors` non c'è (vedi sopra).

- [x] **MRIQC senza manifest approvato non limitava CPU e memoria**: con manifest approvato (il caso delle prove)
  gira il runner generico e `--nprocs`/`--omp-nthreads`/`--mem-gb` arrivano a MRIQC; senza approvazione girava
  `hive_worker/mriqc.py`, la cui riga di comando non li passava (MRIQC si dimensionava sul nodo). *Corretto in
  sviluppo per alfa-2* (limiti dal cgroup). Nota: `mem_gb` automatico è il 90% del limite, non della richiesta.
  **2026-12-27**: verificato in `mriqc.py` e `test_oom.py`.

- [x] **#68 Righe perse nel log del job**: un PUT di solo log che falliva per rete o 5xx veniva scartato e la
  posizione avanzava comunque (in C11 a un job su 10 manca la riga finale di MRIQC; che sia questa la causa di C11
  non è verificato). *Corretto in sviluppo per alfa-2* (ritentativi, poi coda fino allo stato finale).
  **2026-12-27**: verificato nel codice e in `test_secret_log.py`.

- [x] **#72 CLI e batch**: `run <dataset>` stampa solo id di cartella; `job <batch_id>` dà 400; manca `girder-bids cancel`.
  **2026-12-27**: `run` e `job` stampano sessione, cartella e job (`--mask` oscura le etichette); `job` e `h.job`
  accettano l'id di un batch; `girder-bids cancel`. Provato col Girder finto, non sullo stack.

- [x] **#75 Derivati del validator**: `.log` con codici ANSI; "limit unknown" nel picco di memoria fuori da un
  cgroup con limite. (Il `README` che citava un `Container` assente è corretto.)
  **2026-12-27**: il log del tool caricato non ha codici colore; senza limite il log dice "not detected".

- [x] **#76 Client, minori**: `h.datasets()` elenca anche i derivati senza percorso e `Dataset` non ha `.name`;
  `download-derivatives` senza risultati esce con 0; `tools mriqc` stampa la firma Python.
  **2026-12-27**: `h.datasets()` non elenca i derivati, `Dataset.name`, `download-derivatives` senza risultati esce con 1,
  `tools TOOL` mostra le opzioni della riga di comando.

- [x] **#78 `job --wait` con la sessione cancellata**: esce con `400 Invalid folder id` invece di dire che il job è
  stato annullato o che la sessione non c'è più (prova del ricercatore, 2026-12-27).
  **2026-12-27**: `job --wait` e `wait()` dicono che la cartella non esiste più, con lo stato del job.

- [x] **#84 Processi zombie dopo l'annullamento** nel container del worker (il worker è PID 1 e non raccoglie i nipoti);
  da valutare un init (`tini`) nelle immagini dei tool, attenzione a `memory.oom.group` e al marker `job.json`.
  **2026-12-27**: il worker (PID 1) raccoglie i figli orfani fra un job e l'altro; niente `tini` (vedi lezione 25 in
  `docs/lezioni-worker.md`). Provato con un contenitore dove Python è PID 1.

- [x] **#87 `h.<tool>.usage()` stampa `h.mriqc.mriqc(...)`** invece di `h.mriqc.run(...)`, che è il metodo documentato.
  **2026-12-27**: `usage()` mostra `h.<tool>.run(...)`.

- [x] **Chiave apt di NodeSource senza impronta fissata** nel `Dockerfile` (fiducia sulla sola HTTPS); da fissare con
  lo sha256 come per tini.
  **2026-12-27**: `sha256sum -c` nel `Dockerfile`. L'impronta è quella della chiave già presente nell'immagine
  `girder-dev` locale (chiave 6F71F525...9B1BE0B4), non riscaricata; il `Dockerfile` non è stato ricostruito.

- [x] **#85 "limit unknown" accanto al picco di memoria** fuori da un cgroup con limite: testo chiaro (2026-12-27). Il resto di
  #85 è aperto come #85b.
- [x] **Il log del job non diceva il comando eseguito** (prova del ricercatore): ora l'output del tool comincia con
  `Command: ...` (etichette mascherate con `***`, cartelle di lavoro sostituite da `{input_dir}`,
  `{output_dir}`, `{work_dir}`) (2026-12-27).
- [x] **#94 Secret dei worker in chiaro**: `GET bids_hive/settings` li restituiva tutti. Ora solo `hasSecret`; il nuovo
  secret compare una volta nella risposta della PUT che lo genera. In sviluppo. Anche `GET system/setting` del core
  (solo admin) ora dà solo `hasSecret` (2026-12-27, commit da fare); `s5.py` prende i secret dei worker del deploy dal
  Secret `neurogirder`, non cerca quelli dei worker registrati a mano.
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
