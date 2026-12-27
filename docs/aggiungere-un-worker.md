# Aggiungere un worker BIDS Hive

Un worker e' l'immagine di un tool (`hive-worker/`) registrata in *Admin → Plugins → BIDS Hive → Workers*.
Due modi, scelti per worker:

| Modo (pagina admin) | Chi chiama | Quando | Serve al worker |
|---|---|---|---|
| **Girder delivers** (`push`, default) | Girder → worker | stessa rete Docker, stesso cluster, rete privata | URL raggiungibile da Girder, secret |
| **Worker asks** (`pull`) | worker → Girder | altra macchina, altro cluster, dietro NAT | solo HTTPS in uscita verso Girder, secret |

In pull non servono VPN ne' porte in ingresso: il worker verifica il certificato di Girder e si autentica col
secret nell'header `X-Diadema-Worker-Secret`; per ogni job riceve un solo token, valido per quel job.
Col job token, finche' il job e' in esecuzione, il worker legge solo i file che il server ha scelto per quel
job (input, sidecar e metadati ereditati; per i tool sul dataset, l'albero della cartella bersaglio) e scrive
progresso, log e risultati. Non riceve alcun token del proprietario. La macchina vede comunque le immagini dei
pazienti dei job che esegue: registrare solo macchine fidate.

## Variabili del worker

| Variabile | Significato |
|---|---|
| `GIRDER_API_URL` | URL con `/api/v1`. In pull deve essere `https`; `http` solo per host interni |
| `WORKER_SECRET` | secret generato dalla pagina admin (almeno 32 caratteri) |
| `WORKER_TOOLS` | tool offerti, separati da virgola (vuoto = tutti quelli dell'immagine) |
| `WORKER_MODE` | `push` (default) o `pull` |
| `WORKER_MAX_JOBS` | pull: esce dopo N job (0 = mai) |
| `WORKER_MAX_IDLE` | pull: esce dopo N secondi senza lavoro (0 = mai) |
| `REQUESTS_CA_BUNDLE` | CA interna con cui verificare Girder |
| `WORKER_READY_FILE` | pull: file creato al claim, per la sonda di prontezza del pod (vedi Kubernetes) |

## Passi comuni

1. Pagina admin, Workers: *Add worker*, nome, modo, tool; **Save**. Copiare subito il secret: non si rivede
   (la pagina mostra solo *set*). Cambiare URL o modo di un worker salvato ne genera uno nuovo, da ricopiare.
2. Avviare il worker (sotto).
3. **Test** (push) o **Last contact** (pull): tool e manifest offerti. **Approve** i manifest.

Revoca: deselezionare *Enabled*, rimuovere il worker o *Regenerate*, poi Save. Per un worker pull vale
subito anche per i job in esecuzione: il loro token e' cancellato e tornano in coda (o in errore, se i
tentativi sono esauriti). Per un worker push i job gia' consegnati finiscono: annullarli se serve.

Aggiornamento: Girder e le immagini dei worker vanno aggiornati insieme. Un worker precedente rifiuta i job
(aspetta un token che non viene piu' inviato) e i job restano in coda.

**Spazio su Girder.** Se i job falliscono al caricamento dei risultati con `insufficient free space`, il disco
dell'assetstore ha meno di 10 GB liberi: vedi "Spazio libero riservato dall'assetstore" nei README di
`deploy/testing` e `deploy/full`.

## Nuovo tool o suite: solo manifest e immagine

Per un tool o una suite che il runner generico sa eseguire non si tocca il codice di server, worker o client.

1. **Manifest**, uno per comando, in una cartella (es. `ants-worker/manifests/<tool>.yaml`). `tool` e' l'id
   (minuscole, cifre, `-`, `_`); `cli` il nome del comando (`N4BiasFieldCorrection`, `3dSkullStrip`, `@SSwarper`,
   `antsBrainExtraction.sh`: niente spazi ne' `/`); `suite: {id, title, group}` raggruppa i comandi (`group`,
   facoltativo, tra `bias-correction`, `brain-extraction`, `registration`, `segmentation`, `diffusion`,
   `quality-control`, `surface`, `lesion`, `statistics`, `conversion`, `other`); `advanced: true` su un parametro lo mette in secondo piano.
2. **Nomi degli output** (`results.files`): `{entities}` (solo in testa) sono le entita' BIDS dell'immagine in
   ingresso, sub e ses compresi; `{suffix}` il suo suffisso. `{entities}_desc-n4_{suffix}.nii.gz` diventa
   `sub-01_ses-01_acq-mprage_desc-n4_T1w.nii.gz`. Senza `{entities}` davanti si mette `sub-XX_ses-YY_`. L'immagine
   di riferimento e' il primo file del primo ruolo nell'ordine del manifest, che da' anche il datatype della
   cartella. Estensioni: `.nii.gz .tsv .csv .json .txt
   .h5 .mat .bval .bvec .mgz .stats .annot .label .lta` (un `.json` dichiarato vince sul sidecar
   generato).
3. **Immagine**: sopra quella del tool, con `hive_worker` come in `lst-worker/Dockerfile.push`, piu':

   ```dockerfile
   COPY ants-worker/manifests /opt/manifests
   ENV WORKER_MANIFEST_DIR=/opt/manifests
   ```

   Con `WORKER_MANIFEST_DIR` il worker offre solo quei manifest (`WORKER_TOOLS` li restringe ancora). Un file non
   valido, un tool dichiarato due volte o la cartella mancante fermano l'avvio.
4. **Thread**: per i manifest con `suite` e senza parametri `limit: cpus` il runner imposta `OMP_NUM_THREADS`, `ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS`, `MKL_NUM_THREADS` e
   `OPENBLAS_NUM_THREADS` alle CPU del contenitore. Per fissarle: `ENV` nell'immagine, o `env NOME=valore` in testa
   a `command`.
5. Registrare il worker, **Test**, **Assign** sui tool offerti, **Save**, **Approve** (dopo aver letto i
   **details**).

Esempio funzionante (la shell come tool): `hive-worker/tests/fixtures/suite/`, con i test
`hive-worker/tests/test_suite_manifest.py` e `bids_hive/plugin_tests/test_suite_manifest.py`.

Cosa richiede ancora codice: gli input presi dai derivati, gli argomenti posizionali dei file in ingresso (ogni
ruolo ha il suo flag), i riassunti numerici (`summary` e' un parser Python) e la coorte, che legge solo i tool storici.

## Unità senza sessioni (`sub-XX` senza `ses-*`)

Un soggetto con cartelle di datatype e nessuna `ses-*` è un'unità di acquisizione lanciabile come una sessione.
Per il worker cambiano tre cose:

- `session_label` manca dai kwargs del job (la chiave non è inviata, mai `null`): leggerla con
  `kwargs.get("session_label")`, non con `kwargs["session_label"]`.
- Nomi dei file e dei derivati senza `_ses-`: `sub-01_T1w.html`, `sub-01_<tool>-<job>.log`. Il server rifiuta
  con 400 un nome che contiene `_ses-` quando manca la sessione (eccetto l'albero e la run config in `logs/`).
- Cartelle senza livello `ses-`: `sub-01/<datatype>/` (input e derivati).

Il soggetto misto (`ses-*` e cartelle di dati dirette) non è un'unità: il lancio diretto è un 400, nel batch le sessioni
partono e le cartelle dirette restano fuori (avviso nel pannello). Derivati e log: `ctx.open_tool_log()` e i
`results.files` del manifest seguono lo stesso schema.

## Blocco `qc` del manifest (facoltativo)

Dice come valutare a mano il risultato del tool nella pagina QC di BIDS Hive (insiemi di revisione). Nessun
codice per tool: server e viewer leggono solo questo blocco. Esempi in `freesurfer.yaml`, `lstai.yaml`,
`mriqc.yaml` (cartella `hive-worker/hive_worker/manifests/`).

```yaml
qc:
  unit: session            # session | image (image solo con all_matching, un caso per immagine)
  layers:                  # al massimo 16; esattamente una base, mai optional
    - {role: base,    from: output, path: mri/T1.mgz}
    - {role: labels,  from: output, path: mri/aparc+aseg.mgz, contour: true, opacity: 0.6}
    - {role: overlay, from: input, input: flair}          # un ruolo di input del manifest
    - {role: surface, from: output, path: surf/lh.white, optional: true}
  report: "**/{stem}.html" # facoltativo: .html, una parte letterale, {stem} obbligatorio con unit: image
  reasons: [skull_strip]   # id [a-z0-9_]{1,32}, al massimo 20, aggiunti ai motivi predefiniti
```

- `path`: relativo alla cartella del tool, ammesso solo con `results.tree`; niente `..`, `.`, segmenti vuoti, glob.
- `name` al posto di `path`: un file di `results.files.outputs`.
- Base, overlay e labels: solo `.nii`, `.nii.gz`, `.mgz`. Le superfici FreeSurfer non hanno estensione.
- Il blocco cambia il digest: alzare `version` e rifare **Test** e **Approve**.

## Secret dei worker Docker

Non passare `WORKER_SECRET` sulla riga di comando: resta nella history della shell. Metterlo, con le altre
variabili del compose, in `deploy/remote-worker/.env` (ignorato da git, letto da `docker compose` per i file di
quella cartella; le variabili esportate nella shell hanno la precedenza):

```bash
# solo la prima volta: `install` svuota un .env già esistente
[ -e deploy/remote-worker/.env ] || install -m 600 /dev/null deploy/remote-worker/.env
# poi scrivere le variabili con un editor; i comandi sotto si lanciano dalla radice del repository
```

## (a) Docker sulla stessa rete (push)

```
# deploy/remote-worker/.env
GIRDER_NETWORK=girder-dev-network
WORKER_SECRET=
```

```bash
docker compose -f deploy/remote-worker/compose.push.yml up -d --build
```
URL da registrare: `http://hive-mriqc-push:8000`.

## (b) Docker su un'altra macchina (pull)

```
# deploy/remote-worker/.env
GIRDER_API_URL=https://girder.example.org/api/v1
WORKER_SECRET=
# facoltative (0 = senza limite)
# WORKER_MAX_JOBS=0
# WORKER_MAX_IDLE=0
```

```bash
docker compose -f deploy/remote-worker/compose.pull.yml up -d --build
```

Il compose ha `restart: unless-stopped`: con `WORKER_MAX_JOBS` o `WORKER_MAX_IDLE` il worker esce e Docker lo
riavvia. Serve a riciclare il processo, non a spegnere la macchina.

Il filesystem del container e' in sola lettura (scrivibili solo `/tmp` e la cache di MRIQC).
Con la CA interna di `deploy/full`, estrarre `ca.crt` (vedi `deploy/full/README.md`), montarlo e impostare
`REQUESTS_CA_BUNDLE` (righe commentate in `compose.pull.yml`);
il nome host pubblico deve essere nel certificato del server.

## (c) Kubernetes

Costruire e pubblicare l'immagine (`docker build -f hive-worker/mriqc.Dockerfile .`), poi in
`deploy/remote-worker/k8s/` sostituire `girder.example.org`, `registry.example.org` e l'IP della NetworkPolicy.

```bash
kubectl apply -f namespace.yaml -f networkpolicy.yaml
cp secret.example.yaml secret.yaml   # incollare il secret; il file e' ignorato da git
kubectl apply -f secret.yaml
kubectl apply -f scaledjob.yaml      # con KEDA: da zero a maxReplicaCount pod
# oppure: kubectl apply -f deployment.yaml   (repliche sempre accese)
```

KEDA legge `GET /bids_hive/workers/queue` (`{"queued": n}`) col secret del worker. Il suo operatore deve
raggiungere Girder e fidarsi del certificato; con una CA interna va configurata anche in KEDA (cartella
`/custom/ca` dell'operatore, oppure `authMode: "apiKey,tls"` con il parametro `ca`; non provato).

**Primo contatto con KEDA:** senza job in coda non parte nessun pod, quindi la pagina admin non ha ancora
manifest da approvare. Per i tool che richiedono l'approvazione avviare un pod a mano una volta
(`kubectl create job --from=...` non vale per gli ScaledJob: usare `deployment.yaml`, o un `docker run` con
`WORKER_MODE=pull` e `WORKER_MAX_IDLE=30`), poi Approve. Vale anche dopo un aggiornamento dell'immagine che
cambia il manifest.

Piu' repliche condividono una sola registrazione (nome e secret); ogni processo esegue un job alla volta.
Un pod fermato con SIGTERM (drain, scale down) restituisce subito il job (le prime 3 volte non consuma un
tentativo). Un pod che muore senza SIGTERM lascia il job RUNNING: allo scadere della lease (5 minuti) torna in
coda (max 3 tentativi).

La coda conta solo i job che il worker puo' prendere secondo il suo ultimo contatto (tool dichiarati, e impronta uguale a
quella approvata; un tool senza manifest approvato viene contato, e girerebbe senza i limiti del manifest:
approvarlo prima di attivare lo ScaledJob). Prima del primo contatto conta tutti i tool assegnati, per far partire il primo pod. Se dopo un
aggiornamento dell'immagine la coda resta a 0, avviare un pod a mano e approvare il manifest. Con repliche di
immagini diverse sulla stessa registrazione vale l'ultima che ha chiamato.

**Copie in piu' e prontezza.** La coda scende solo quando un pod fa il claim, qualche secondo dopo essere
partito: in quella finestra KEDA vedrebbe la coda ancora piena e creerebbe altri pod. `scaledjob.yaml` lo evita
con `WORKER_READY_FILE`, una `readinessProbe` sul file e `pendingPodConditions: ["Ready"]`: un pod senza job
conta come "in attesa". Prova su minikube (massimo 10 pod, raffiche da 3 job): senza 1 raffica su 5 con 3 pod
in piu', con 0 su 5.

## Risorse e autoscaling

Tre livelli, ognuno deciso in un posto solo.

1. **Il tool dentro il pod: il worker.** CPU e memoria del contenitore si leggono dai cgroup
   (`hive_worker/limits.py`): un parametro del manifest con `limit: cpus` o `limit: memory_gb` (es. `nprocs` e
   `mem_gb` di MRIQC, `openmp` di FreeSurfer, `threads` di LST-AI) vale la risorsa del contenitore se vuoto e non
   la supera se indicato (memoria: 90% del limite). Senza, MRIQC in un pod da 4 CPU e 10 GiB su minikube ha usato
   16 processi e visto 30 GB; con, 4 processi e 9 GB.
2. **Quanti pod e di che taglia: il deploy.** Uno ScaledJob per classe di risorse, ognuno registrato in Girder
   come worker pull con i suoi tool: la coda di ogni registrazione conta solo i job dei suoi tool. Esempio di
   classe GPU (LST-AI), da aggiungere a una copia di `scaledjob.yaml`:

   ```yaml
   nodeSelector: {gpu: "true"}                 # etichetta del gruppo di nodi GPU
   tolerations: [{key: nvidia.com/gpu, operator: Exists, effect: NoSchedule}]
   resources:
     limits: {nvidia.com/gpu: 1, cpu: "8", memory: 16Gi}
   ```
3. **Quante macchine: il cluster.** Cluster Autoscaler o Karpenter aggiungono nodi quando ci sono pod in attesa
   per mancanza di risorse e li tolgono a vuoto (un gruppo GPU puo' scendere a zero). Tetti: `maxReplicaCount`
   per classe, una `ResourceQuota` sul namespace, una `PriorityClass` per non scalzare altri carichi
   (`deploy/remote-worker/k8s/priorityclass.yaml`):

   ```yaml
   apiVersion: v1
   kind: ResourceQuota
   metadata: {name: hive-worker, namespace: hive-worker}
   spec:
     hard: {limits.cpu: "32", limits.memory: 128Gi, requests.nvidia.com/gpu: "2"}
   ```

Docker senza Kubernetes: niente autoscaling, N repliche del worker pull (`--scale`); ogni replica usa il proprio
volume `/tmp` e il limite di `compose.pull.yml` (`WORKER_CPUS`, `WORKER_MEMORY`).

**Memoria.** Il worker dichiara a Girder il limite del suo cgroup (`memory.max`); senza limite leggibile vale
`WORKER_MEMORY_GB`. Girder non gli consegna (e non conta per KEDA) i job il cui manifest approvato chiede di più
(`resources.memory_gb`, GiB, il picco). Senza nessuna delle due dichiarazioni nessun filtro. Altre variabili
facoltative: `WORKER_IMAGE` (riferimento dell'immagine, finisce in `GeneratedBy.Container`) e
`WORKER_TOOL_VERSION` (versione del tool se il comando di versione non risponde; le immagini del repo la fissano).

**Segreto.** `WORKER_SECRET_FILE` (percorso di un file in un volume scrivibile): il worker lo legge e lo cancella
prima di eseguire i tool. Adatto a contenitori usati una volta (un `ScaledJob` con initContainer): un contenitore
riavviato sul posto non lo ritrova. `WORKER_SECRET` resta valida (con un avviso nel log): i compose del repo la usano,
perche' i secret di Compose sono montati in sola lettura e non si possono cancellare. In tutti i casi il processo si
rende non "dumpable", quindi i tool non leggono il suo ambiente ne' la sua memoria.

Senza un limite nel cgroup del contenitore il worker ricade sulle risorse della macchina: un pod con sole
`requests`, i limiti a livello di pod (pod-level resources, invisibili dal contenitore) o un compose senza
`cpus`/`mem_limit`. Mettere sempre `limits` sul contenitore del worker.

Limite noto: lo stesso tool su classi di taglia diversa non sceglie la classe in base all'input (Girder non
conosce le risorse richieste da un job). Se servira' (worker eterogenei per lo stesso tool, OOM con input
grandi), il passo successivo e' un blocco `resources` nel manifest e la capacita' dichiarata dal worker al claim.
