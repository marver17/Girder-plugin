# Scalabilità dei worker con KEDA: valutazione (2026-12-25)

Sola analisi del codice a HEAD 68d21aa (agente girder-architect); nulla installato. **[L]** letto nel codice o nei
documenti, **[D]** dedotto. Decisione dell'utente: i test pesanti (C2, C5–C8, C10, C11) si fanno sul cluster
Kubernetes vero, non su minikube.

## Come scala oggi
- **Push non scala con le repliche** [L]: il dispatcher (`pull_jobs.py`) salta una registrazione con un job RUNNING,
  quindi N pod dietro un Service eseguono un job alla volta. Push+HPA non serve; push resta per i worker fissi
  (validator).
- **Pull + ScaledJob** [L] (`deploy/remote-worker/k8s/scaledjob.yaml`): trigger `metrics-api` su
  `GET /bids_hive/workers/queue` (`valueLocation: queued`, `targetValue 1`, `strategy: accurate`), un pod per job.
  Il conteggio è per registrazione (QUEUED, tool assegnati e dichiarati, manifest approvato). Claim atomico,
  lease 300 s, heartbeat 100 s, massimo 3 tentativi, SIGTERM restituisce il job. Già provato su minikube in piccolo
  (piano-alfa F1.i).
- Il reaper gira nel thread del dispatcher: un processo Girder deve averlo attivo.

## Guasti
- **C6 pod ucciso** [L]: il job torna in coda alla scadenza del lease; un OOM si ripete fino a 3 volte. I derivati
  sono atomici per file: quelli del primo tentativo restano finché il rilancio non li sostituisce per nome.
- **C7 rete staccata** [L]: requeue con token revocato; [D] il vecchio pod calcola ma non scrive.
- **C8 Girder riavviato** [L/D]: heartbeat e progresso tollerano errori, download e upload no: un riavvio durante un
  trasferimento manda il job in ERROR. Può fallire "0 job persi": si decide dopo la prova sul cluster.

## Problemi da sistemare
1. **`--mem-gb` decimale** [L]: il 90% del limite (14.4 a 16Gi, 9.9 a 11Gi) veniva rifiutato da MRIQC. Corretto in
   `hive_worker/runner.py` (`_within_limits`: GB interi per difetto); va ricostruita l'immagine. Un valore
   frazionario scelto a mano resta rifiutato da MRIQC.
2. **Memoria** [L]: lo ScaledJob chiede 6Gi, il picco misurato di MRIQC T1w è 9,7 GiB su un soggetto, oltre 11 GiB su un altro: request = limit 16Gi (a 11Gi un T1w di ds004199 a 0,8 mm e' andato in OOM, passo 7).
3. **Manifest** [L]: per il namespace `neurogirder` mancano `imagePullSecrets`, CA interna e `REQUESTS_CA_BUNDLE`,
   `enableServiceLinks: false`, uscita verso ingress-nginx:443; `ipBlock` segnaposto. Fare un componente
   `deploy/k8s/components/mriqc-keda/` con `maxReplicaCount: 4` e `rollout.strategy: gradual`.
4. **Un solo worker per tool**: con push e pull registrati per `mriqc` si contendono i job: disattivare il push.
5. **Segreto del trigger** [L]: KEDA usa il segreto del worker, che permette anche `claim`. Accettabile per l'alfa;
   più avanti una chiave di sola lettura della coda. Nessun rate limit sulle rotte pubbliche.
6. **Cold start** [L/D]: un tool senza manifest approvato viene contato nella coda (`_eligible`): KEDA crea i pod e
   MRIQC gira senza `--nprocs`/`--mem-gb`, dimensionato sull'host (rischio OOM). **Approvare il manifest prima di
   attivare lo ScaledJob** (un pod a mano, Test e Approve). La coda resta 0 solo se il manifest approvato ha
   un'impronta diversa da quella offerta dal worker. Immagini
   grandi (MRIQC 4,4 GB, LST-AI circa 19 GB): pre-pull con DaemonSet prima di misurare.
7. **FreeSurfer** [D]: il PVC dei soggetti è RWO; con ScaledJob si perde la ripresa. Job lunghi:
   `safe-to-evict: "false"` con l'autoscaler dei nodi.

## FreeSurfer e LST-AI (2026-12-26, solo render)
Componenti `deploy/k8s/components/freesurfer-keda/` e `lstai-keda/`: stesso schema di `mriqc-keda`, in pausa,
`maxReplicaCount: 2`.
- **Nodi separati** [D]: etichetta `neurogirder.io/tool`; le immagini (26,5 e 19,3 GB) insieme non stanno nel disco
  effimero di un nodo (circa 45 GB allocabili).
- **Soggetti di recon-all** [D]: `emptyDir` da 10Gi invece di un volume Cinder (quota residua circa 53 GB); si perde
  la ripresa (`keep_subject_dir`, `-autorecon2`...), che resta solo sul worker push.
- **Risorse**: FreeSurfer 4 CPU e 16Gi (manifest: 8 GB), LST-AI 8 CPU e 16Gi (manifest); request = limit.
- **Da misurare**: picco di RAM e durata di recon-all `-all` e di LST-AI su T1w reali, disco effimero usato,
  tempo di pull delle immagini, read-only del filesystem. LST-AI gira con la HOME dell'immagine non scrivibile
  (i modelli di HD-BET sono li'), come nel run vero su Docker.

## Collo di bottiglia [D]
La RAM dei nodi, non Girder. Misurato: MRIQC T1w con `nprocs=1` impiega 11 min e ha picco 9,7 GiB su un soggetto, oltre 11 GiB su un altro (circa 5,4 job/h
per pod). Con pod da 2 CPU e 16Gi (request = limit; a 11Gi un T1w di ds004199 e' andato in OOM) un nodo da 64 GiB e 16 CPU ne regge 3 (l'allocatable e' sotto 64), circa
16 job/h se il tempo resta 11 min (con 2 CPU forse meno: da misurare). 190 T1w con 4 pod su due nodi: circa 9 h. Girder (1 replica, 2 CPU/2 GiB) va misurato con alberi FreeSurfer o
molti pod. `_MAX_BATCH_TARGETS = 200` limita la richiesta, non il throughput.

## Piano C5 sul cluster vero
1. Immagine MRIQC con la correzione di `mem_gb`, in Harbor per digest.
2. KEDA con Helm (`kedacore/keda`, namespace `keda`), versione fissata e compatibile con Kubernetes (matrice da
   controllare), immagini in Harbor, CA in `/custom/ca`, IP di KEDA ammesso dall'Ingress.
3. Worker pull `mriqc` registrato, push disattivato, un pod a mano, Test e Approve.
4. ScaledJob: request = limit 2 CPU e 16Gi (4 pod = 8 CPU e 64Gi: almeno due nodi da 64 GiB; verificare
   l'allocatable prima del giro a 4), pre-pull sui nodi.
5. Stessi 20 soggetti e parametri, `maxReplicaCount` 1 → 2 → 4 cambiato solo a coda vuota; a ogni giro variante
   nuova o `force` (controllare con `dryRun`). Attesi circa 220, 110, 55 min.
6. Criteri: a 4 pod tempo ≤ 1/3 di quello a 1; 20/20 riusciti, nessun ritentativo; mai più di N pod; 0 pod Running
   entro 5 min dalla coda vuota.
7. Metriche in CSV: creazione/inizio/fine dei job, attesa pod → claim, tempo di pull, picco RAM/CPU, CPU/RAM/latenza
   di Girder, spazio assetstore, OOM ed eviction.
8. Poi C6, C7 (recupero ≤ circa 6 min, il vecchio pod non scrive) e C8 breve (< 5 min) e lungo (> 5 min).

**Su minikube** solo una prova breve con bids-validator in ScaledJob (CA interna, NetworkPolicy, Ingress, 0→1→0);
niente immagini pesanti (disco di sistema dell'host al 93%).

## Non verificato
Stato del cluster vero, comportamento interno di KEDA (`accurate`), `skipCompleted` per variante, versione di KEDA.
