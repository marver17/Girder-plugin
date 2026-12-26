# Caso di studio: la piattaforma come runner per codice custom

Proposta (2026-12-26): usare Girder + BIDS Hive come "runner" sul cluster per il codice custom del ricercatore,
con dati che ha in locale, in modo semi-automatico (niente caricamenti, container o build a mano). Gli strumenti
non custom (MRIQC, FreeSurfer, LST-AI, validator) restano sui worker già presenti.

Stato: solo analisi, nulla di implementato. Prima il parere del ricercatore (researcher-tester), poi la proposta
dell'architetto (girder-architect), che parte da quel parere.

## 1. Parere del ricercatore

Opinione da utente abituato a CLI e SLURM, basata su README del client e lezioni dei worker, senza prove sul sistema.

### Quando serve

- Sì: pipeline Python su molte sessioni con dati già in Girder; inferenza deep learning su GPU (il caso più forte).
- No: statistica sui derivati (pochi MB, si scarica e si lavora in locale); codice che cambia ogni dieci minuti,
  QC visivo, un soggetto solo; chi ha SLURM con i dati sullo stesso filesystem.
- MATLAB solo se si risolve la licenza (o MATLAB Runtime). Training con tanti esperimenti: resta su SLURM.

### Cosa scrive il ricercatore

Un comando e un file di una decina di righe (sintassi ipotetica):

```bash
girder-bids exec ./segmenta.py /collection/X/ds001 --sub 01            # prova
girder-bids exec ./segmenta.py /collection/X/ds001 --gpu 1 --mem 16G   # batch
```

```yaml
# runner.yaml, accanto allo script
env: requirements.txt        # oppure environment.yml o un'immagine già pronta
inputs: [anat/*_T1w.nii.gz]
resources: {cpu: 4, memory_gb: 16, gpu: 1}
command: python segmenta.py {t1w} --out {outdir}
```

- `requirements.txt` con versioni fissate; Dockerfile solo come via d'uscita; niente notebook come unità di esecuzione.
- Contratto "leggo file, scrivo in una cartella": nessun SDK da importare nel codice.
- La piattaforma costruisce l'ambiente (cache per hash, nessuna ricostruzione se cambia solo lo script), monta solo
  gli input, raccoglie `{outdir}` in `derivatives/<nome>-<variante>/`, gestisce retry e log.
- È quasi il manifest attuale: partire da un "manifest personale" su poche immagini base approvate (Python+nibabel,
  PyTorch CUDA, R), con lo script come input. La build di ambienti arbitrari viene dopo.

### Dati in locale

- "Far girare il codice dove stanno i dati" vuol dire il PC del ricercatore: allora la piattaforma non serve. Quindi
  si carica una volta e si riusa.
- A 500 kB/s: 100 T1w (circa 1,5 GB) circa 50 minuti; 100 soggetti con fMRI/DWI (circa 50 GB) circa 28 ore, solo
  dalla rete d'istituto.
- `exec` deve confrontare gli hash, caricare solo ciò che manca (idealmente solo gli input dichiarati) e dire prima
  quanto: "carico 34 file, 510 MB, circa 17 min, in `/user/io/scratch`, continuo?".
- Paure: caricamento silenzioso di dati non pseudonimizzati, copie duplicate che divergono, scratch visibile ad altri
  o mai cancellato. Servono destinazione privata di default, scadenza dichiarata, server nell'istituto, e upload di
  dati clinici da casa solo se la politica lo permette.

### Provenienza (per pubblicare)

Senza doverla chiedere: hash dello script e del repository git (con avviso se ci sono modifiche non committate),
digest dell'immagine e `pip freeze` effettivo, comando, parametri, seme, modello di GPU, versione CUDA, digest dei
pesi, hash degli input, log completo, `dataset_description.json` con `GeneratedBy`, e un export per rifarlo fuori
(`girder-bids export-run JOB_ID` con immagine, script e riga `apptainer run`).

### Ciclo provo, sbaglio, correggo

È il punto che decide l'adozione: se ogni errore di import costa dieci minuti di build e coda, il ricercatore se ne va.

```bash
girder-bids exec s.py DS --sub 01 --follow     # log in diretta, traceback intero
girder-bids exec s.py DS --local --sub 01      # stessa immagine, sul proprio PC
```

Errore di build distinto da errore dello script, output parziali scaricabili quando fallisce, OOM detto chiaramente
("superati 8 GiB") invece di un lease scaduto con tre tentativi identici. Jupyter interattivo: altro prodotto.

### GPU e limiti

Posizione in coda, GPU richieste e libere, limiti di tempo e memoria noti prima del lancio, `--max-parallel`, picco
di RAM e durata a fine job, Cancel che libera davvero la GPU.

### Adozione

Sì se: un comando più dieci righe e il secondo lancio parte in meno di un minuto; il batch salta le sessioni fatte e
rilancia solo le fallite; derivati BIDS e provenienza automatici.

Scappa se: debug alla cieca (build lenta, log troncati, errori senza traceback); deve aspettare l'admin per ogni
modifica allo script (riapprovazione per digest va bene per l'immagine, non per il proprio codice, purché isolato);
upload opachi o risultati non riproducibili fuori.

### Cosa riusare da altri

Nextflow (`-resume`, cache per hash), SLURM (risorse dichiarate, `--array`, `sacct` leggibile), NeuroDesk (immagini
pronte e versionate), Binder (ambiente da `requirements.txt`), Brainlife (provenienza per ogni output, senza dover
impacchettare un'"app" prima di provare), Galaxy (storia rilanciabile).

### Versione minima da provare

`exec` di un solo script, su immagini base approvate, con dati già in Girder, prima su una sessione e poi in batch.
Upload automatico dal PC e build di ambienti dopo.

### Rischio principale

Esecuzione di codice arbitrario sul cluster con dati clinici. Minimo richiesto: nessuna rete in uscita, token limitato
al job e ai soli input, nessun segreto del worker visibile al processo del tool (lezioni 4 e 16 in
`docs/lezioni-worker.md`), regola chiara su chi può lanciare cosa.

## 2. Proposta dell'architetto

Analisi di girder-architect sul codice del 2026-12-26 (commit 7997991), senza prove. Il modello a job regge senza
toccare dispatcher, lease e reaper; il lavoro vero è isolare lo script dal worker.

### Architettura

- `girder-bids exec` carica lo script in un item privato e chiama una nuova rotta
  `POST /bids_hive/session/:folderId/exec`; il server crea un job `diadema_pull` come gli altri.
- Un worker generico per immagine base approvata (`exec-python`, poi `exec-torch` con GPU, poi `exec-r`), registrato
  in `diadema.workers`, modo pull, un job per pod.
- Capacità e identità separate: `diademaCaps=["exec-python"]` per la consegna, campo `tool` del job `x-<nome>` per
  `diadema.x-<nome>` sulla cartella e `derivatives/x-<nome>-<variante>/`; altrimenti due script sulla stessa sessione
  si darebbero 409 (`_claim_session`). Il prefisso `x-` è vietato ai manifest.
- Lo script va in `kwargs.code` (id file e sha512 fissato al lancio), dentro `_job_file_ids`; il worker lo scarica con
  `GET job/:id/file/:fileId` e rifiuta un hash diverso.
- Contratto: `python script.py <input_dir> <output_dir>`; `input_dir` mini-BIDS come `runner._download_bids`;
  `runner.yaml` con `name`, `env`, `inputs` (modalità come `T1w`, non glob), `args`, `timeout`, risorse.
- Uscita `output_dir/<datatype>/sub-XX[_ses-YY]_*` caricata con la rotta dei derivati esistente; niente albero libero,
  niente HTML mostrato nell'interfaccia (XSS).
- Provenienza: `variants` e `_write_provenance` estesi (sha512 di script e input, commit git e avviso di modifiche,
  immagine per digest, `pip freeze`, comando, seme, GPU/CUDA); copia dello script in `code/` del derivato.
- Si approva il manifest dell'immagine (`runner: "exec"`, campo `image` per digest, comando fisso, tetti su MB e
  file), non `runner.yaml`. Il digest è una dichiarazione: la fiducia resta in chi registra il worker.

### Dati in locale

- Fase 1: `girder_bids.upload` (staging `bids_import`, ripresa per sha512, `check`, `promote`) verso una cartella
  privata dell'utente; i derivati nascono lì dentro, quindi privati.
- Manca: incrementale su un dataset già pubblicato, caricamento dei soli input dichiarati, preventivo, scadenza con
  pulizia admin (sul modello di `cleanupStuckJobs`), quota.
- Worker pull sul PC: no. Un worker pull prende i job di chiunque abbia quel tool e porterebbe dati altrui sul
  portatile; sul PC si usa `--local`.

### Ambiente

- Fase 1: solo immagini base approvate.
- Fase 2: tool `envbuild` su un worker senza dati paziente e con un mirror dei pacchetti: installa
  `requirements.txt` (versioni e hash fissati, solo wheel) e salva l'archivio del venv in Girder, chiave digest
  dell'immagine più hash dei requirements; il job `exec` lo scarica e gira senza rete.
- Scartate: immagini derivate con BuildKit (i `RUN` non sono isolati e leggono il segreto di push: `job.sh` non va
  mai alimentato con file degli utenti) e cache venv condivisa sul worker (avvelenabile).

### Debug

- Log in diretta già presenti (`ctx.flush_tool_log` → `PUT /job/:id`, `wait(verbose=True)` nel client).
- Nessuna build per cambiare script; controllo della sintassi nel client; una replica sempre accesa di `exec-python`
  per restare sotto il minuto.
- OOM: con il sandbox in un container separato il worker sopravvive e chiude in ERROR con un messaggio chiaro,
  senza ritentativi (da provare).
- `--local` con `docker run --network none` e la stessa immagine; `export-run` per Apptainer; output parziali in
  `logs/`, mai fra i derivati.

### Sicurezza

- `clean_env` non basta: un processo con lo stesso UID nello stesso container legge `/proc/<worker>/environ` e
  ottiene `WORKER_SECRET`. Vale anche per i tool attuali, che però sono approvati.
- Due container: `worker` (segreto, token, I/O) e `sandbox` (immagine base, UID diverso, filesystem in sola lettura,
  nessun segreto), un volume condiviso, un esecutore che fa un job e termina.
- Il volume condiviso è ostile: il worker apre log e output senza seguire link (oggi `_tree_files` li controlla,
  `flush_tool_log` no).
- Rete in Kubernetes: la NetworkPolicy vale per pod, non per container; serve un namespace dedicato con uscita solo
  verso l'ingress di Girder e senza DNS (la policy `dns` della base apre un canale di uscita).
- Token già limitato agli input (`_job_file_ids`); nuovo setting `diadema.exec_users`, vuoto = nessuno.
- Quote: risorse fissate per classe nel deploy, `runner.yaml` chiede entro il tetto; tetto di tempo; massimo di job
  RUNNING per utente in `claim_job` (oggi FIFO); `ResourceQuota` sul namespace.
- Audit nel job e nella provenienza; GPU con limite sul sandbox e `maxReplicaCount`.

### Tappe

- T0, dimostrabile (L): una sessione, `exec-python`, compose senza rete. Rotta `exec` e validatore di `runner.yaml`,
  `runner: exec` e `image` in `manifest.py`, `kwargs.code`, `tool` distinto dalla capacità, `exec_users`, worker a due
  container, immagine base, client `exec --follow`, test ostili (link, lettura del segreto, rete).
- T1 (M): batch, provenienza completa, `--local`, tetto per utente, OOM leggibile.
- T2 (M): Kubernetes e GPU (namespace, policy, ScaledJob, `exec-torch`).
- T3 (M): upload dal PC (preventivo, incrementale, scadenza, pulizia).
- T4 (L): `requirements.txt` (`envbuild`, archivio del venv, mirror dei pacchetti).

`rest.py` e `pull_jobs.py` sono ad alto rischio: revisione prima di ogni commit; ogni tappa visibile aggiorna `guide/`.

### Cosa riusare

repo2docker solo per la convenzione dei file di ambiente; Apptainer per `export-run` e HPC; immagini NeuroDesk come
basi dopo aver verificato le licenze; `uv` per i venv di T4. Nextflow no: sarebbe un secondo orchestratore senza i
permessi di Girder.

### Rischi

Un container non è una sandbox forte: per utenti non fidati servirebbero gVisor o Kata. Uno script può scrivere nei
risultati tutto ciò che il proprietario può già leggere. Catalogo e coorte non vedranno gli `x-*`. MATLAB resta fuori.

## 3. Decisioni aperte

1. Gli utenti di `exec` sono fidati e nominati dall'admin? La proposta lo assume.
2. Su dataset condivisi i risultati custom vanno in `derivatives/x-*` visibili a tutti, o in T0 solo su dataset
   privati? L'architetto consiglia i privati.
3. Scadenza dello spazio privato, e se l'upload da casa è ammesso.
4. GPU già in T0? Consiglio: no.
5. Esiste o si può avere un mirror dei pacchetti (T4)?
6. Federazione: il codice custom su dati di altri istituti escluso dall'approvazione automatica? Consiglio: sì.
7. Priorità rispetto all'alfa: la funzione è fuori dal perimetro attuale.
