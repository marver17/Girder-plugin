<!-- Analisi del girder-architect del 2026-12-26 (bug #62, #19, #66): base del lavoro di alfa-2. -->
# OOM dei worker: strategia per alfa-2 (bug #62)

Marcatori: [V] letto nel codice o nei documenti; [D] dedotto; [C] conoscenza non verificata (da provare prima di contarci).
Versioni: alfa-1 (13852dd), Girder 5 (`girder>=5.0.0a1` nei pyproject; versione installata non verificata), RKE2, KEDA ScaledJob pull.

## Stato attuale

```
claim -> RUNNING (lease 300 s) -> worker (PID 1, Python) -> Popen(tool, start_new_session)
OOM del cgroup -> muore tutto il container -> nessun PUT -> lease scaduta -> QUEUED (stesse risorse) x3 -> ERROR
```

- Il tool è già un processo figlio: `hive-worker/hive_worker/runner.py:300` e `mriqc.py:215` [V].
- Un figlio che fallisce porta già a ERROR senza rilancio: `runner.py:320-321`, `hive_worker/__init__.py` `_handle` (`ctx.finish(ERROR, ...)`) [V].
- Sul cluster invece il job è stato rimesso in coda dalla lease (registro, C3 del 2026-12-26) [V]. Quindi è morto anche PID 1. La causa più probabile è `memory.oom.group=1`, che il kubelet imposta di default sui container con cgroup v2 da Kubernetes 1.28 [D, C]. Verifica: `cat /sys/fs/cgroup/memory.oom.group` in un pod worker.
- Con Docker/Compose `oom.group` non è impostato: muore solo il figlio e il worker sopravvive [C].

## Problemi, per impatto

1. L'OOM uccide anche il worker: nessuna causa, 300 s di RUNNING falso, 3 tentativi sullo stesso errore (`pull_jobs.py:42,48,209-219,222-232`) [V].
2. `resources.memory_gb` è solo validato (`manifest.py:371-377`), nessuno lo confronta col pod; i valori sono sbagliati (FreeSurfer 8 contro circa 26; MRIQC 8 contro 11,6) (`manifests/freesurfer.yaml`, `manifests/mriqc.yaml:64`) [V].
3. Il componente `deploy/k8s/components/freesurfer-keda/scaledjob.yaml` ha ancora 16Gi, con cui l'OOM è certo (4/4) [V].
4. La cartella mostra sempre "Error while running the job." anche quando la causa è nota (`rest.py:283`) [V].
5. `limits.memory_gb()` usa il limite e non la request (`hive_worker/limits.py`): in burstable MRIQC si dimensiona al 90% del limite [V].

## A. Rilevare l'OOM e chiudere il job

Due casi, da coprire entrambi.

A1, muore solo il figlio (Compose, o kubelet con `singleProcessOOMKill`). Taglia S.
- Leggere `oom_kill` da `/sys/fs/cgroup/memory.events` prima e dopo il comando. Non basta `returncode == -9`: in recon-all muore un nipote (`mri_synthseg`) e lo script esce con un codice suo [D].
- Se il contatore è cresciuto e il codice non è tra quelli accettati: `RuntimeError("Out of memory: limit X GiB, peak Y GiB")`. Il resto (PUT /job/:id, ERROR, nessun rilancio) esiste già.
- Un solo helper in `limits.py`, usato da `runner._run_command` e `mriqc.run`.
- MRIQC (nipype) può restare appeso invece di uscire se gli muore un processo del pool [C]: scrivere subito l'evento nel log del job, senza interrompere.

A2, muore anche il worker (default Kubernetes). Taglia S/M.
- Nessun sidecar né preStop: il preStop non parte su OOM [C], un sidecar non conosce il motivo della morte senza API del cluster. Un watcher lato Girder richiederebbe credenziali del cluster e romperebbe il modello "worker generico per URL".
- Proposta: il container riparte e riferisce di sé stesso.
  - `_handle` scrive in `ctx.tmpdir` un file `job.json` (0600): id job, job token, `boot_id`, limite, ultimo `memory.peak` visto (aggiornato nel ciclo di poll).
  - A fine job il file sparisce con la `rmtree` già presente.
  - `_purge_job_dirs` (oggi cancella e basta) se trova il file fa prima `PUT /job/:id` ERROR: "Worker process killed while the job was running (most likely out of memory): limit X GiB, peak seen Y GiB".
  - `boot_id` diverso (riavvio del nodo): `release`, non ERROR.
  - Se la lease è già scaduta il token è revocato: 401, si ignora.
  - In pull con `WORKER_MAX_JOBS=1`, dopo il rapporto esce con 0 senza prendere altro lavoro.
- Deploy: negli ScaledJob `restartPolicy: OnFailure` e `backoffLimit: 2` (oggi Never e 0). Con `backoffLimit: 1` il pod può essere terminato al primo restart [C]: provare. `deploy/remote-worker/k8s/deployment.yaml` (Always), `compose.pull.yml` (`unless-stopped`, `/tmp` in volume) e `compose.push.yml` (`on-failure:5`) vanno già bene [V].
- Sicurezza: il token su disco è leggibile dal tool (stesso uid). Il tool però può già leggere l'ambiente del worker con il secret da `/proc` [D], quindi non peggiora in modo sostanziale. Da far confermare alla revisione.
- Limite: un SIGKILL non dovuto a OOM (es. `docker stop` oltre il grace) viene segnalato allo stesso modo; il messaggio dice "most likely".

Causa sulla cartella (S): il worker manda `progressMessage="Out of memory (limit X GiB)"`; `update_folder_from_job` lo usa al posto della frase generica quando inizia così.

## B. Stato durante la lease

- Con A2 il RUNNING falso dura il tempo di un restart (decine di secondi) [D]. Resta per la perdita del nodo o per restart impossibile (registry fermo).
- Sconsiglio di ridurre la lease. Heartbeat a lease/3: con 300 s un PUT ogni 100 s, con 120 s uno ogni 40 s; il carico su Girder è trascurabile anche con 100 job [D]. Il rischio è un altro: un'interruzione di Girder o MongoDB più lunga della lease rimette in coda job vivi, il vecchio worker riceve 401 e si annulla, e si perdono ore di recon-all. Nelle prove c'è già stata circa 1 min di 500 [V].
- Utile e piccolo (S): al requeue scrivere `progressMessage="Worker lost, attempt N of 3 queued"` (`_requeue`). Prima della scadenza Girder non sa che il worker è perso: al massimo si può mostrare "ultimo contatto N s fa" ricavato da `diademaLeaseUntil - 300`. "retry at hh:mm" non serve: dopo la scadenza il job è subito in coda.

## C. Politica di rilancio e classi

- Passo 1, gratis con A: dopo un OOM, ERROR e nessun rilancio. I 3 tentativi restano per worker perso senza notizie. L'utente rilancia a mano dopo aver cambiato risorse.
- Passo 2 (M), rifiuto al claim:
  - il worker manda `memory_gib` (limite cgroup grezzo, non il 90%) nel corpo del claim e in `/health`; `_claim_body` ignora le chiavi in più, compatibile nei due versi [V];
  - `claim_job` salta i job che richiedono di più (`resources.memory_gb` del manifest approvato copiato sul job come `diademaMinMemory`); campo assente = nessun vincolo, quindi i worker vecchi continuano;
  - `queuedJobs` filtra con la memoria dell'ultimo contatto (`WorkerContact`), altrimenti KEDA crea pod che non prendono nulla;
  - serve un messaggio visibile per un job che nessun worker può prendere, altrimenti resta in coda in silenzio.
- Passo 3 (L, #19 e #62), classi e promozione: su OOM `diademaMinMemory = limite + 1` e QUEUED solo se esiste un worker registrato più grande, altrimenti ERROR. Due ScaledJob per tool (small, large), due voci in `diadema.workers` con gli stessi tool; la URL di KEDA porta la soglia (`/bids_hive/workers/queue?min=16`). Il dispatcher push usa la memoria di `/health`. Farlo solo se il passo 1 non basta: con 4 soggetti FreeSurfer un solo pod dimensionato sul picco è sufficiente.

## D. Picchi dinamici lato cluster

| Opzione | Giudizio |
|---|---|
| Burstable (request < limit) | Sì, se i picchi non coincidono. Per SynthSeg coincidono (è all'inizio). Con un solo recon-all per nodo (podAntiAffinity obbligatoria su hostname) il problema sparisce: request 20, limite 45. |
| request = limit | Più sicuro; serve almeno 30Gi (a 26 un pod è morto), cioè 1 pod su un nodo da 55 GiB. |
| NodeSwap / LimitedSwap | Buono per picchi brevi. GA in 1.34 [C]; vale solo per pod Burstable, in proporzione alla request [C]. Configurazione dei nodi. Dati paziente in swap: swap cifrato. |
| In-place resize | No: servirebbe qualcuno che ridimensioni prima del picco, e il pod non ha accesso alle API (`automountServiceAccountToken: false`) [V]. |
| VPA | No per i picchi: Prometheus a 30 s non li vede, il VPA li sottostima [V registro/studio, C per VPA]. |
| `singleProcessOOMKill: true` nel kubelet (1.32+) [C] | Non assorbe il picco ma rende visibile l'OOM già con alfa-1. |

Per l'amministratore: memoria del pod = picco e non media; quanti recon-all per nodo; swap; `singleProcessOOMKill`; dischi.

## E. Ridurre il picco

- Senza codice: `openmp` è già un parametro (`manifests/freesurfer.yaml`), e i 4 thread osservati coincidono con `openmp=4`. Provare `openmp=1` su un soggetto misurando `memory.peak`. Mi aspetto un effetto piccolo: la memoria è dominata dalle attivazioni della rete sul volume conformato [C].
- Flag di recon-all 8.1 per la variante di SynthSeg: non li conosco con certezza. Vanno letti nello script dell'immagine (`grep -n -i synthseg $FREESURFER_HOME/bin/recon-all`) prima di aggiungerli ai `flags.allowed`. Non ho eseguito container.
- Validità: una variante di SynthSeg (`--fast`, `--robust`, crop) può cambiare segmentazione ed eTIV. Se esposta, deve far parte della variante (`variant: true`, il default) e non va mescolata nella stessa coorte. Gli esiti vanno confrontati su alcuni soggetti.

## F. Memoria massima vera

- `memory.peak` del cgroup v2 (kernel 5.19+ [C]), ripiego v1 `memory.max_usage_in_bytes`. `limits.py` legge già `memory.max`, quindi il file system del cgroup è visibile nel pod sotto `restricted` [V per memory.max, D per peak].
- Include la page cache: nel paper va detto, o affiancato ad `anon` di `memory.stat`.
- Vale per la vita del container: esatto per job solo con `WORKER_MAX_JOBS=1`; altrimenti scriverlo come "container peak".
- Passo 1 (S, solo worker): riga nel log del job `memory peak 25.4 GiB of 45 GiB`. Passo 2 (S): campo `memory_peak_gib` nei risultati e nella provenienza (`variants._record`).

## Architettura proposta (responsabilità)

- hive-worker: unico a leggere il cgroup; diagnostica l'OOM (A1, A2), misura il picco, dichiara la memoria.
- bids_hive: stato e politica (requeue, rifiuto al claim, classi); non parla mai con le API del cluster.
- deploy: restartPolicy, dimensioni, anti-affinity, swap, kubelet.

## Piano a tappe

| # | Passo (taglia) | File | Uscita | Chi |
|---|---|---|---|---|
| 0 | Configurazione, senza toccare il codice di alfa-1 | overlay/componenti, nodi | recon-all 4/4 oltre SynthSeg; OOM forzato dà ERROR | sessione principale + amministratore |
| 1 | A1 + picco nel log (S) | `hive_worker/limits.py`, `runner.py`, `mriqc.py` | OOM in Compose: ERROR con limite e picco | girder-plugin-developer |
| 2 | A2 marker e restart (S/M) | `hive_worker/__init__.py`; `scaledjob.yaml` di mriqc-keda, freesurfer-keda, lstai-keda, `deploy/remote-worker/k8s/scaledjob.yaml` | pod con limite basso: ERROR entro 1 min, un solo tentativo, nessun pod rilanciato | girder-plugin-developer, poi sessione principale sul cluster |
| 3 | Causa su cartella e requeue (S) | `rest.py` (ALTO RISCHIO, stato), `pull_jobs.py` (ALTO RISCHIO) | la pagina mostra la causa | girder-plugin-developer |
| 4 | Manifest e componente: FreeSurfer 30, MRIQC 12; `freesurfer-keda` non più a 16Gi (S) | manifest, scaledjob | Test + Approve rifatti | sessione principale |
| 5 | Rifiuto al claim (M) | `pull_jobs.py`, `rest.py` (ALTO RISCHIO), `__init__.py` del worker, `models/worker_contact.py` | un pod piccolo non prende job grandi; KEDA non crea pod a vuoto | girder-plugin-developer |
| 6 | Classi e promozione (L, facoltativo) | `pull_jobs.py`, `rest.py`, `settings.py`, deploy | OOM su small, riuscita su large | dopo decisione |

Documentazione per i passi 1-5: `guide/` (guide-writer), `docs/aggiungere-un-worker.md`, `docs/lezioni-worker.md`, CHANGELOG. Revisione di sicurezza per il passo 2 (token su disco).

Rischi: un'immagine worker nuova richiede di ricostruire FreeSurfer (26,5 GB) e riapprovare i manifest se cambiano; le prove del paper restano su alfa-1.

## Test da scrivere

- `hive-worker/tests/test_runner.py`: cgroup finto, `oom_kill` cresce e tool esce 1 e -9: messaggio "Out of memory"; contatore fermo: messaggio attuale; file assenti (cgroup v1, host): nessun errore.
- `hive-worker/tests/test_pull_mode.py`: marker presente all'avvio: un PUT ERROR col token, cartella rimossa; `boot_id` diverso: release; 401: nessun errore; job finito o SIGTERM: nessun marker; con max_jobs=1 nessun claim successivo. Aggiornare il monkeypatch di `_purge_job_dirs` (riga 164) se cambia firma.
- `bids_hive/plugin_tests/test_pull_jobs.py`: ERROR dal worker non torna in coda; messaggio su cartella e item; requeue con messaggio; (passo 5) claim con memoria insufficiente, campo assente, conteggio di `queued`.
- Prova sul cluster: pod con limite 1Gi e un tool che alloca, con e senza `singleProcessOOMKill`.

## Subito, solo configurazione (alfa-1 invariata)

1. `singleProcessOOMKill: true` nel kubelet dei nodi FreeSurfer (file di configurazione del kubelet, riavvio di RKE2) [C]. Se funziona, con il codice di alfa-1 muore solo il figlio, il worker manda ERROR "failed (exit N)" subito e non c'è rilancio. Risolve (a) e (c) di #62; il motivo resta generico. Da provare su un pod di prova.
2. Un recon-all per nodo (podAntiAffinity) con request 20 / limit 45, oppure request = limit = 30Gi. Con 2 nodi: 2 soggetti in parallelo invece di 4.
3. Swap sui nodi FreeSurfer, se l'amministratore accetta.
4. Per mantenere 2 per nodo: lanciare i soggetti a scaglioni, così i picchi iniziali non coincidono (fragile).
5. Misurare `memory.peak` a mano (`kubectl exec ... cat /sys/fs/cgroup/memory.peak`) durante le prove.

`restartPolicy: OnFailure` da solo, senza il passo 2, non va fatto: il worker ripartito prenderebbe un altro job.

## Decisioni aperte

1. Dopo un OOM: nessun rilancio (consigliato) o un rilancio solo su classe più grande (passo 6)?
2. Si può chiedere all'amministratore `singleProcessOOMKill` e swap sui nodi FreeSurfer?
3. FreeSurfer in alfa-2: un soggetto per nodo garantito, o due burstable con rischio?
4. Il rifiuto al claim (passo 5) serve in alfa-2 o bastano manifest corretti e causa leggibile?
5. Job token scritto su disco nel pod (passo 2): accettabile?
