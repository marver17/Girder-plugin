# Registro dei passi sul cluster Kubernetes (base per la guida)

Sessione su minikube del 2026-12-25 (profilo `neurogirder`, contesto kubectl `neurogirder`). Segnaposto:
`<IP_MINIKUBE>`, `<IP_HOST_DOCKER>` (l'host visto dal nodo), `<CIDR_POD>`, `<utente>`. Nessuna password, token o
segreto: stanno in `deploy/k8s/overlays/minikube/.env` (ignorato da git). Comandi dalla radice del repository;
istruzioni stabili in `deploy/k8s/README.md`.

"Interrompe l'accesso": **sì** = Girder o Keycloak non rispondono durante il passo.

## A. Creazione del cluster (ricostruito)

### A1. Profilo con i dati sul disco da 50 GB
- Comando: `minikube start -p neurogirder --driver=docker --cpus=6 --memory=10g --addons=ingress --mount --mount-string=/run/media/<utente>/neurogirder-k8s:/mnt/neurogirder`
- Atteso: il nodo vede il disco ext4. Ottenuto: sì.
- Insidia: con destinazione `:/data` il nodo minikube monta sopra il proprio volume e i dati finiscono sul disco
  di sistema, senza errori. Soluzione: `/mnt/neurogirder`. Controllo: `minikube -p neurogirder ssh -- findmnt /mnt/neurogirder`.
- Insidia: NTFS non va bene per Mongo/PostgreSQL: file immagine ext4 sulla partizione, montato con
  `udisksctl loop-setup` e `udisksctl mount` (da rifare dopo un riavvio della macchina, prima di `minikube start`).
- Interrompe: cluster nuovo.

### A2. Immagini del progetto
- Comando: `REGISTRY=harbor.neurogirder.internal/neurogirder deploy/k8s/build.sh`
- Ottenuto: immagini `girder`, `bids-validator-worker`, `dnsmasq` con tag SHA corto (`-dirty` se l'albero ha
  modifiche); tag scritti in `overlays/minikube/tag/`.
- Insidia: un errore DNS momentaneo sul registry pubblico fa fallire la build; rilanciare.
- Insidia: la build include le modifiche non committate di tutto il repository.
- Interrompe: no.

### A3. Harbor di prova, segreti, immagini nel registry
- Comando: `deploy/k8s/minikube/setup.sh` (15 minuti circa la prima volta)
- Ottenuto: `.env` e CA generati, Harbor installato su `/mnt/neurogirder`, immagini caricate.
- Insidie: va rilanciato dopo ogni `minikube start` (il nodo perde la riga di Harbor in `/etc/hosts`); con
  `local-storage` le cartelle devono esistere prima dei pod (`prepare-node.sh`, lo fa lo script); se manca
  `registry.json` il robot account `pull` esiste già in Harbor: cancellarlo e rilanciare.
- Interrompe: no (se l'applicazione è già su, l'Ingress viene al più ricaricato).

### A4. Applicazione
- Comando: `kubectl --context neurogirder apply -k deploy/k8s/overlays/minikube`, poi `deploy/k8s/coredns-forward.sh neurogirder`
- Ottenuto: tutti i pod pronti in circa un minuto.
- Insidie: il Service `girder` iniettava `GIRDER_PORT=tcp://…` (risolto con `enableServiceLinks: false`); il Job
  di bootstrap non si aggiorna: dopo un cambio di immagine `kubectl -n neurogirder delete job girder-bootstrap`.
- Interrompe: **sì** se l'applicazione era già su.

### A5. Prova
- Comando: `deploy/k8s/smoke-test.py --ip <IP_MINIKUBE>`
- Ottenuto: login, worker, validazione di un dataset sintetico, copia di cartella: tutto ok; dati cancellati.
- Interrompe: no.

### A6. Accesso dal browser
- In `/etc/hosts` dell'host: `<IP_MINIKUBE> girder.neurogirder.internal keycloak.neurogirder.internal harbor.neurogirder.internal`
- Importare `deploy/k8s/overlays/minikube/certs/ca.crt` nel browser (una CA nuova a ogni rigenerazione di `certs/`).
- Insidia: l'Ingress è chiuso per default; l'overlay minikube ammette `<IP_HOST_DOCKER>/32` e `<CIDR_POD>`.

### A7. Riavvio di tutto lo stack (prova di persistenza)
- Comando: `kubectl --context neurogirder -n neurogirder delete pod --all`
- Ottenuto: pod di nuovo pronti in circa un minuto, file caricato prima ancora leggibile.
- Interrompe: **sì**.

## B. Login Keycloak (ricostruito)

### B1. Dipendenza mancante
- Sintomo: il login Keycloak non veniva offerto; in Girder mancava `python-keycloak`.
- Modifica: `oauth2/setup.py`, `python-keycloak>=5,<6` (provata la 5.12.0; limite inferiore alzato a 5 dopo la revisione, la 4 non è provata). `verify` resta attivo e usa
  `REQUESTS_CA_BUNDLE`; senza il bundle la connessione fallisce (`SSLError`), come deve.

### B2. Nuova immagine di Girder
- Comandi: `TAG=<tag> REGISTRY=… deploy/k8s/build.sh` (da una copia di `HEAD` più la modifica a `oauth2`, per non
  includere lavori in corso di altri), `deploy/k8s/build.sh --tag-only` con lo stesso `TAG`, `deploy/k8s/minikube/setup.sh`.
- Insidia (disco): build più copie nel nodo hanno portato il disco di sistema da 30 a 25 GB liberi. Soluzione:
  `docker rmi` dell'immagine Girder dell'host dopo il push; Girder e celery-worker a 0 repliche, poi
  `crictl rmi --prune` nel nodo (tornati a 31 GB). Il comando può dare `DeadlineExceeded` sulle immagini grandi.
- Interrompe: **sì** (`scale --replicas=0`), no il resto.

### B3. Realm, client, utente di prova
- Comandi: `kcadm.sh` nel pod (vedi README, sezione Keycloak): realm `neurogirder`, client confidential `girder`,
  utente `researcher1` (email `researcher1@example.org`, verificata), password casuale in `users.env`
  (`KEYCLOAK_RESEARCHER_PASSWORD`).
- Insidia: la sessione di `kcadm` sta in `/tmp` del pod e si perde al riavvio: rifare `config credentials`.
- Interrompe: no.

### B4. Utente e impostazioni di Girder (REST, token admin)
- `POST /api/v1/user` (`researcher1`, stessa email; password locale in `users.env`, `GIRDER_RESEARCHER_PASSWORD`),
  poi `PUT /api/v1/system/setting` per `oauth.keycloak_*` e `oauth.providers_enabled`.
- Insidia: la registrazione è `closed`: senza l'utente creato prima, il primo login Keycloak è rifiutato.
- Insidia: i valori vanno nel corpo della richiesta, non nella query (finirebbero nei log di Girder).
- Interrompe: no.

### B5. Prova del flusso
- Da script (`requests` con la CA): URL del provider, form di Keycloak, callback, `GET /user/me`.
- Ottenuto: 302 verso il callback, 303 con `girderToken`, utente `researcher1`. Il pulsante nel browser non è stato
  premuto da me.
- Interrompe: no.

### B6. Allineamento dopo le nuove voci in `.env`
- Comando: `kubectl … delete job girder-bootstrap` e `apply -k`.
- Insidia: **ogni modifica a `.env` cambia il nome del Secret e riavvia tutti i pod**. L'utente ha visto un errore
  nginx `503` per un paio di minuti (Girder a replica unica; Keycloak si è riavviato una volta). Avvisare prima.
- Interrompe: **sì**.

## C. Preparazione per l'upload di ds004199 (ricostruito)

### C1. Assetstore a 40Gi
- Copia di sicurezza nel nodo: `sudo cp -a /mnt/neurogirder/assetstore /mnt/neurogirder/assetstore.bak-pre40Gi` (poi
  rimossa a verifica fatta).
- Comandi: Girder e celery-worker a 0 repliche, job di bootstrap cancellato, `kubectl -n neurogirder delete pvc
  assetstore`, `kubectl delete pv neurogirder-assetstore`, patch dell'overlay minikube a `40Gi` (PV e PVC),
  `apply -k`.
- Insidia: un PVC su PV statico non si ridimensiona (`only dynamically provisioned pvc can be resized`). Il PV è
  `Retain`: i file restano. La capacità di un `hostPath` è solo dichiarata, non è una quota.
- Ottenuto: PVC e PV `Bound` a 40Gi, file conservati. Disco montato: 44 GB liberi su 49.
- Interrompe: **sì**.

### C2. Utente e collection
- `researcher1` (vedi B4). Collection `OpenNeuro` con `POST /api/v1/collection` (`public=false`) e
  `PUT /api/v1/collection/<id>/access`: `researcher1` in scrittura, admin proprietario, nessun gruppo, non pubblica.
- ID della collection: `6b2e82ab4aff527fe150cdfc`.
- Interrompe: no.

### B7. Password degli utenti di prova fuori da `.env` (dopo la revisione)
- Problema: le password di `researcher1` stavano in `.env`, che alimenta il Secret `neurogirder`; nessun pod le usa,
  ma ogni rotazione riavviava tutti i pod.
- Modifica: copiate in `overlays/minikube/users.env` (ignorato da git, permessi 600). Restano anche in `.env` finché
  non si concorda un riavvio: toglierle da lì cambia il Secret e riavvia i pod.

### B8. Password Keycloak di `researcher1` non accettata dal browser
- Sintomo: la pagina di Keycloak rispondeva "Invalid username or password" con la password di `users.env`; utente
  abilitato, email verificata, nessuna azione richiesta.
- Causa probabile: la password impostata in Keycloak non coincideva più con quella salvata nel file (non verificata).
- Soluzione: `kcadm.sh set-password` con il valore letto da `users.env` su stdin dentro il pod (mai sulla riga di
  comando dell'host), poi prova con il token endpoint del realm (200).

## D. Worker MRIQC sul cluster

### D1. Stima del disco
- `docker manifest inspect nipreps/mriqc@sha256:1681044b…`: 1,45 GB compressi (un layer da 1,2 GB), circa 4,4 GB
  scompattati (ultimi 4 byte di ogni layer gzip). Disco di sistema prima: 28 GB liberi.
- Interrompe: no.

### D2. Build
- `docker build -t harbor.neurogirder.internal/neurogirder/mriqc-worker:26.1.1 -f hive-worker/mriqc.Dockerfile .`
- Insidia: il download ha superato i 10 minuti; la prima build, con `timeout 590`, è stata interrotta.
- Interrompe: no.

### D3. Push in Harbor passando dal nodo
- `docker save … | docker exec -i neurogirder ctr -n k8s.io images import --no-unpack -`, `docker rmi`, `ctr images push`.
- Insidia: push fallito (`timeout awaiting response headers`) sul layer da 3,9 GB: containerd smette di aspettare
  mentre Harbor sta chiudendo il blob. Soluzione: blob caricato una volta con `curl` dal nodo (201 in 45 s), poi
  di nuovo `ctr images push`. Annotati anche `proxy-read/send-timeout=900` sull'Ingress di Harbor (e in
  `components/harbor/values.yaml`); da soli non bastavano.
- Insidia (disco): durante il caricamento l'Ingress tiene la richiesta in un file temporaneo (circa 4 GB, poi
  liberati); minimo visto 15-16 GB liberi.
- Pulizia: immagine dell'host rimossa, blob rimasto nel content store del nodo (`ctr content rm`),
  `docker builder prune --filter until=2h` (1,8 GB).
- Interrompe: no.

### D4. Componente e apply
- Overlay minikube: `components/mriqc` attivo, limite di memoria del pod a 7Gi (il nodo ha 10 GB).
- `kubectl --context neurogirder diff -k …` prima dell'apply: solo Deployment e Service nuovi; `.env` non toccato.
- `kubectl --context neurogirder apply -k deploy/k8s/overlays/minikube`: pod pronto in circa 40 s (pull 23 s).
- Riavvii: nessun pod esistente riavviato.
- Interrompe: no.

### D5. Registrazione e prove
- Worker `mriqc`, push, `http://diadema-pull-worker:8000`, tool `mriqc` e `mriqc-group`, secret
  `DIADEMA_WORKER_SECRET` (script di prova, come `smoke-test.py --register-only`; validatore invariato).
- **Test**: ok per `mriqc` e `validator`. Manifest `mriqc` e `mriqc-group` non approvati.
- Dal pod: Girder via Ingress 200; MongoDB e Internet bloccati. TemplateFlow incluso nell'immagine
  (`~/.cache/templateflow`, 55 MB); che basti a un run si vede solo col primo job.
- Limiti del pod: 4 CPU, 7 GiB. Il kubelet dichiara invece 16 CPU e 31 GB (quelli dell'host): senza manifest
  approvato MRIQC si dimensiona su quelli e rischia l'OOM. Approvare il manifest prima del job.
- Disco di sistema alla fine: 21 GB liberi.
- Interrompe: no.

### D6. Approvazione del manifest `mriqc`
- Su richiesta dell'utente, come admin via REST: `POST /bids_hive/workers/test?name=mriqc` (ok), poi
  `POST /bids_hive/workers/manifest/approve` con il digest restituito dal Test.
- Esito: 200, manifest `mriqc` versione 6 approvato. `mriqc-group` resta non approvato.
- Interrompe: no.

## E. Aggiornamento di Girder a `a0bd667` e primo job MRIQC

### E1. Immagine dal codice committato
- `git archive a0bd667 | tar -x -C <cartella temporanea>` (senza `trame-app/`), poi
  `docker build -t neurogirder/girder-base -f Dockerfile .` e
  `docker build -t harbor.neurogirder.internal/neurogirder/girder:a0bd667-kc -f deploy/k8s/Dockerfile .`
- Ottenuto: circa 4 minuti (cache), 2,66 GB; `python-keycloak` 5.12.0, bundle web dei plugin e script di bootstrap
  presenti. `oauth2/setup.py` di `a0bd667` contiene già la dipendenza. Disco di sistema: 21 → 20 GB liberi.
- Interrompe: no.

### E2. Push in Harbor e tag
- Come D3 (`docker save | ctr images import`, `docker rmi`, `ctr images push`, `ctr images rm --sync`): meno di un
  minuto, senza errori.
- `deploy/k8s/build.sh --tag-only` con `TAG=a0bd667-kc` scrive lo stesso tag per le tre immagini del progetto;
  validatore e dnsmasq (invariati) hanno ricevuto in Harbor il tag aggiuntivo
  (`POST /api/v2.0/projects/neurogirder/repositories/<nome>/artifacts/fd296aa-kc/tags`).
- Interrompe: no.

### E3. Apply
- `kubectl -n neurogirder delete job girder-bootstrap`, poi `apply -k`; `.env` e `users.env` non toccati.
- Ottenuto: rollout di `girder`, `celery-worker`, validatore e `dnsmasq` in circa 17 s, un solo riavvio di Girder,
  `GET /system/version` 200, plugin `bids_hive` e `bids_import` 1.0.0b1 caricati, nessun traceback nel log. Poi
  rimossa dal nodo la vecchia immagine (`crictl rmi`). Disco di sistema: 18 GB liberi.
- Interrompe: **sì** (meno di un minuto).

### E4. Memoria per MRIQC
- Il job T1w è stato ucciso (OOMKilled) con limite del pod a 7Gi e a 8Gi. Nodo portato da 10 a 15 GB a caldo
  (`docker update --memory 15g neurogirder`, resta finché il profilo non viene ricreato) e limite a 11Gi nell'overlay
  minikube; `apply -k` riavvia solo il pod MRIQC. Il nodo e `kubectl` non richiedono altro.
- Per tornare indietro: `docker update --memory 10g neurogirder` e limite del pod più basso (MRIQC T1w non ci sta).
- Interrompe: no.

### E5. Job di prova
- `POST /api/v1/bids_hive/session/<id sub-00001>/run/mriqc` come `researcher1` (riga in `docs/registro-test-alfa.md`).
- Riuscito al quarto lancio. Disco alla fine: sistema 18 GB liberi, dati 35 GB liberi su 49.
- Interrompe: no.

### Decisione dell'utente sulla memoria del nodo
- Il nodo minikube resta a 15 GB (`docker update --memory 15g neurogirder`) per ora. Correzione di `mem_gb`
  (intero nel manifest `mriqc`) rimandata.

## F. Aggiornamento di Girder a `68d21aa` (dataset senza sessioni)

### F1. Immagine dal codice committato
- Come E1, con `git archive 68d21aa -- . ':!trame-app'`. Tag `68d21aa-kc`, 2,66 GB, circa 40 s con la cache;
  `python-keycloak` 5.12.0, bundle web e script di bootstrap presenti.
- Interrompe: no.

### F2. Push in Harbor senza passare dal nodo
- Problema: la procedura D3 (`ctr images import`) avrebbe copiato 2,66 GB sul disco di sistema, portandolo sotto la
  soglia di 15 GB liberi.
- Soluzione: script temporaneo che legge `docker save` in streaming e carica con l'API del registry di Harbor
  (CA del cluster, verificata) solo i blob mancanti, poi il manifest OCI. Caricati 725 MB; nessuna copia nel nodo
  prima del pull. Validatore e `dnsmasq` (sorgenti invariati) con il tag aggiuntivo, come in E2. Immagini dell'host rimosse.
- Interrompe: no.

### F3. Apply
- `deploy/k8s/build.sh --tag-only` con `TAG=68d21aa-kc`, `delete job girder-bootstrap`, `apply -k`; `.env` e `users.env`
  non toccati.
- Insidia: `kubectl diff -k` con il job di bootstrap ancora presente fallisce (`spec.template` immutabile): cancellare il
  job prima anche del diff.
- Ottenuto: rollout in 16 s, un solo riavvio di Girder, `GET /system/version` 200, rotte di `bids_hive` e `bids_import`
  attive, 0 traceback; keycloak, Mongo, RabbitMQ e PostgreSQL non riavviati. Vecchia immagine rimossa dal nodo.
- Disco di sistema (liberi, `df -BM`): 17,1 GiB prima, minimo 15,5 GiB, 18,4 GiB alla fine. Disco dati: 35 GB liberi su 49.
- Interrompe: **sì** (meno di un minuto).

### Login Keycloak dal browser (conferma dell'utente)
- Con l'immagine `68d21aa-kc` l'utente conferma che l'accesso funziona ("funziona"). Il problema aperto in B8
  (password non accettata dal browser) e' chiuso.

## G. Dismissione di minikube (2026-12-25)
- Su richiesta dell'utente ("ci spostiamo sul cluster deployato"): cancellati i dati dei volumi persistenti sul disco
  del cluster (assetstore 2,4 GB con ds004199 e derivati MRIQC, MongoDB, Keycloak, RabbitMQ, registry Harbor 9,6 GB),
  poi `minikube delete -p neurogirder` (container, volume Docker, contesto kubectl).
- Restano: il disco `neurogirder-k8s` vuoto (marcatore e `lost+found`), `overlays/minikube/` (i segreti, git-ignorati),
  le righe `*.neurogirder.internal` in `/etc/hosts` della macchina di sviluppo. Disco di sistema: 35 GB liberi.

## H. Deploy sul cluster RKE2 (OpenStack)

Fase A (2026-12-25): KEDA e Harbor. `<FIP>` indirizzo pubblico del load balancer, `<CIDR_POD>`, `<CIDR_NODI>`,
`<ClusterIP_Traefik>`; overlay `overlays/<rke2>/` (git-ignorato). Contesto del kubeconfig del cluster, sempre esplicito.

### H1. Verifica
- 8 nodi Ready (3 control plane, 5 worker), RKE2 1.36; nessun namespace `neurogirder`, `harbor`, `keda`, nessun PV.
- `rke2-traefik` e' un NodePort con `externalTrafficPolicy: Cluster`, senza PROXY protocol.

### H2. Overlay e segreti (solo locale)
- Middleware `allowlist`: `<CIDR_POD>` e `<CIDR_NODI>`. La restrizione vera e' `allowed_cidrs` sul load balancer
  (configurata dall'utente): Traefik non vede l'indirizzo del client.
- `gen-secrets.sh <rke2> <FIP>` senza `REGISTRY_*` (niente `registry.json` per ora).

### H3. KEDA 2.21.2 (chart dal tgz locale)
- `kubectl create namespace keda`; `kubectl -n keda create configmap internal-ca --from-file=ca.crt=...`;
  `helm install keda <tgz> -n keda -f overlays/<rke2>/keda-values.yaml --wait`.
- Circa 4,5 minuti; un riavvio per pod in attesa del Secret dei certificati, poi tutto Ready, APIService disponibile.
- Deviazioni: immagini da `ghcr.io` (Harbor non le contiene ancora); `hostAliases` come valore del chart invece che
  con una patch. ScaledJob non applicato.

### H4. Harbor 1.20.0
- `HARBOR_ALLOW=<CIDR_POD>,<CIDR_NODI> HARBOR_CHART=<tgz> components/harbor/install.sh <contesto> <rke2> --traefik`
  (crea namespace `harbor`, Secret `tls`, due NetworkPolicy, Middleware `allowlist`, release `harbor`).
- Circa 4 minuti; `jobservice` riavviato 4 volte finche' `core` non era pronto. PVC Cinder `Retain` legati:
  registry 100Gi, database 2Gi, redis 1Gi, jobservice 1Gi (primo aggancio di redis riuscito dopo alcuni tentativi).
- Dalla macchina di sviluppo: `/api/v2.0/ping` 200 con la CA interna verificata, `/v2/` 401, porta 80 404.
- Non verificato: rifiuto da un indirizzo non ammesso; pull dai nodi.

### H5. Da fare (utente)
- `/etc/hosts` e CA di Docker sulla macchina di build; sui nodi `overlays/<rke2>/nodes-harbor.yaml` (playbook).
- `readTimeout` di Traefik (60 s) e timeout del load balancer (50 s) da alzare prima del push delle immagini grandi.

### H6. Build nel cluster (2026-12-26)
- Push dal PC via Ingress non praticabile (upload circa 500 kB/s, `readTimeout` di Traefik 60 s): scelta la build
  nel cluster, `components/build/` e `build.sh --cluster` (guida `docs/build-nel-cluster.md`).
- Applicato con `builder.sh up`: namespace `neurogirder-build`, ConfigMap, NetworkPolicy e StatefulSet `buildkitd`.
  Nessun pod ne' volume: kube-controller-manager non attivo (2 istanze su 3 non ready, lease non rinnovata).
  Prove fermate li'; nessuna modifica a `kube-system` o `harbor`.
- Da fare: ripristinare il control plane, `builder.sh up`, build di prova senza push (validator, girder); utente:
  `harbor-netpol.yaml` e `harbor-robot-push.sh <rke2>`, poi `build.sh --cluster`.
- Poi, col control plane ripristinato: build interattive riuscite (validator, MRIQC, LST-AI), ma le lunghe cadono col
  riavvio di un kube-apiserver (websocket 1006 di `kubectl exec`).
- Job autonomi: `components/build/job.sh`, segreto `harbor-robot-push.sh <rke2> --secret`. Verificato con `NOPUSH=1`:
  validator (2 min 28 s) e redis; forme con volume effimero in dry-run server. Con `Host: harbor-core:80` il realm
  del token e' `http://harbor-core:80/service/token`.
- Con il segreto creato dall'utente: build e push dai Job riusciti per dnsmasq, mongo, redis, rabbitmq, postgres,
  keycloak e freesurfer-worker (8 Job in parallelo sui worker). Girder fermo oltre 40 min al `chown -R /opt/venv
  /plugins` (copia di tutto il venv su volume Cinder, CPU quasi a zero): Dockerfile corretto (installazioni gia' come
  `girder`, niente `chown -R` finale), build completa in 7 min, proprietari e reinstallazione come `girder` verificati.

### H7. Deploy di NeuroGirder (2026-12-26)
- Tag `ab7d726`: `build.sh --tag-only`, render e dry-run sul server, `apply -k deploy/k8s/overlays/<rke2>`, poi
  `tlsstore.example.yaml` (nessun TLSStore presente prima). Il dry-run sul server di tutto l'overlay richiede che il
  namespace esista gia'.
- Quota Cinder (500G, 297G gia' consumati, circa 125G non nostri): il PVC dell'assetstore da 250Gi restava Pending
  (`VolumeSizeExceedsAvailableQuota`). Cancellato il Job concluso di build di FreeSurfer, che teneva un volume
  effimero da 80Gi (immagine gia' in Harbor). Il PVC da 250Gi si e' poi agganciato da solo; per decisione
  dell'utente l'assetstore e' 150Gi: volume ancora vuoto (nessun container partito), PV messo a `Delete`, cancellati
  PVC, pod in attesa e Job di bootstrap, poi di nuovo `apply -k`. La cache di build (60Gi) resta.
- Pull lenti dai nodi: girder (718 MB compressi) 9 min 30 s, keycloak (250 MB) 3 min. Le immagini dei tool sono
  molto piu' grandi: scaricarle in anticipo, prima di lanciare job.
- Keycloak riavviato una volta al primo avvio (startup probe esaurita), poi Ready.
- Esito: tutti i pod Ready, bootstrap completato in 3 min 39 s, ScaledJob in pausa. Dalla macchina di sviluppo, con la
  CA interna verificata: `system/version` 200, Keycloak 302 verso `/admin/`, porta 80 404. Dai pod: Girder raggiunge
  `keycloak.` e `girder.` via `hostAliases` con `REQUESTS_CA_BUNDLE`, e il validator sulla 8000.
- Keycloak configurato dall'utente con `setup-keycloak.sh`: `/api/v1/oauth/provider` elenca Keycloak, realm 200. Primo
  login: Keycloak riuscito, Girder risponde "Registration on this instance is closed" (nessun utente Girder con quella
  email; voluto con la registrazione chiusa). Da decidere: registrazione via Keycloak con approvazione dell'admin.
- Velocita' di pull misurata di nuovo a build ferme (pod di prova, poi cancellati): girder 718 MB in 5 min 9 s
  (2,3 MB/s), mriqc-worker 1457 MB in 4 min 48 s (5,1 MB/s). Il tempo del kubelet comprende l'estrazione sul disco del
  nodo: la rete da sola non e' misurata (secondo l'utente fino a 310 MB/s), il disco dei nodi e' il sospetto.
- Import di ds004199 con `deploy/k8s/jobs/openneuro-import`: primo tentativo fermo a 250/771 file (download senza
  timeout), corretto con `socket.setdefaulttimeout(60)` e container riavviato; misure in `docs/registro-test-alfa.md`.
- Non verificato: rifiuto da un indirizzo non ammesso, registrazione dei worker, job.
- Da fare (utente): `overlays/<rke2>/setup-keycloak.sh`, utenti, `smoke-test.py --register-only`, poi MRIQC (README,
  "MRIQC with KEDA", passi 5-8).

### H8. Aggiornamento ad alfa-2 (`dda3fd0`, 2026-12-27)
- Prima: nessun job di Girder QUEUED o RUNNING; cancellato il Job `girder-bootstrap`. `freesurfer-pull` risultava gia'
  in pausa sul cluster, benche' l'overlay lo attivasse.
- Build con `components/build/job.sh` (al massimo 2 in parallelo, stesse immagini base):

| Immagine | Durata | Digest (`sha256:`) |
|---|---|---|
| `girder-base:dda3fd0` | con girder | `c35bbafb26f59b36db45cc71c3410610868fa38b6e4408893872ce1a41363a48` |
| `girder:dda3fd0` | 28 min 37 s | `c272e428f3c387ea8cc234cc886838ac3002c36c5b64cbf34b6c129aa496b0f3` |
| `bids-validator-worker:dda3fd0` | 3 min 53 s | `64b1dfefa0f576d5bccf4fb14837e22369f5877aed9a24de63d0d8b33c85daac` |
| `dnsmasq:dda3fd0` | 1 min 26 s | `77852a086a0ff4667c7c277b81ea36dc8aa05ea55f4c3980a1137b09fb4dbacd` |
| `mriqc-worker:26.1.1` | 4 min 19 s | `008c418045e37368db0f61a73e1ddf93bcee1be693f3ae158914d8642aacbd52` |
| `freesurfer-worker:8.1.0` | 29 min 17 s | `698ca9ebed6463eee5683ee1a9ad3bdfc7faa9012fab0a9e4d8c0ca7b9516228` |
| `lstai-worker:1.2.0` | 20 min 56 s | `ae26e8dce1c9dbafe1e600edf5f5e6fc8aa358d3e7aaf75624121e09f9a0ac61` |

- Problema: `buildctl-daemonless.sh` si arrende dopo 10 tentativi se `buildkitd` e' lento ad avviarsi (pod falliti fra
  girder e validator, riusciti al ritentativo). In `job.sh` ora `BUILDCTL_CONNECT_RETRIES_MAX=60`.
- Problema: quota Cinder a 492G su 500G, i volumi effimeri da 60-80Gi non si creano. Riusare il volume di cache di
  `buildkitd` e' stato scartato (chown ricorsivo di centinaia di migliaia di file per `fsGroup`, e 17 GB liberi).
  Soluzione: nuova opzione `BUILD_NODE` di `job.sh`, `emptyDir` su un nodo FreeSurfer libero (48 GB, tolleranza del
  taint, nodo non modificato), un tool alla volta. Con FreeSurfer restano circa 6 GB liberi: quasi al limite.
  `buildkitd` spento per la prova e poi riacceso; la cache non e' stata cancellata (il kubelet ha cambiato il gruppo
  di una parte dei file).
- Problema (difetto in `dda3fd0`): i `kustomizeconfig.yaml` di `mriqc-keda`, `freesurfer-keda` e `lstai-keda` non
  riscrivevano `volumes/secret/secretName`: i pod avrebbero cercato il Secret `neurogirder` senza suffisso, che non
  esiste. Aggiunto il riferimento prima dell'apply.
- Overlay: tag `dda3fd0`, digest di MRIQC e FreeSurfer, `WORKER_IMAGE` sui due ScaledJob; tolta la patch di memoria di
  `freesurfer-pull` (richiesta da 20Gi a 24Gi, limite 45Gi); entrambi gli ScaledJob in pausa (manifest cambiati).
- Apply: Girder, worker e bootstrap pronti in meno di 5 minuti, `kubectl diff -k` vuoto dopo l'apply.
  `system/version` risponde (letta dal pod), `girder-bids-hive` 1.0.0b2, `girder-bids-import` 1.0.0b1,
  `girder-nifti-viewer` 1.1.0b2, `girder-oauth` 1.0.0; nessun errore nei log (due avvisi "Event binding already
  exists" per `bids_hive` sulla copia di item e cartelle).
- Primo pod MRIQC a mano (coda vuota): partito, uscito dopo 120 s senza lavoro, Job cancellato. FreeSurfer non avviato.
- Errore transitorio dell'API del cluster (TLS handshake timeout) durante le build, senza conseguenze.
- Non verificato: pagina Workers (serve l'accesso admin), job, pull della nuova immagine FreeSurfer (sul nodo dei pod
  restano circa 5 GB liberi per le immagini), accesso dall'esterno attraverso l'Ingress.
- Da fare (utente): Test e Approve di `mriqc` e `mriqc-group` (v7), poi riattivare `mriqc-pull`; rigenerare il secret
  del worker FreeSurfer, aggiornarlo nel file dei segreti dell'overlay, cancellare il Job di bootstrap e applicare,
  primo pod a mano, Test e Approve v5, riattivare `freesurfer-pull`. Restano nel namespace Secret generati da versioni
  precedenti.

### H9. Secret FreeSurfer rigenerato, MRIQC riattivato, manifest v5 (2026-12-27)
- Approvati in `diadema.tool_manifests` (letti da Mongo, solo tool e versione): `mriqc` v7 (impronta uguale a quella
  offerta dal worker), `bids-validator` v1, `freesurfer` **v4** (vecchio). `mriqc-group` non approvato: il worker offre
  la v3 (in H8 era indicata per errore come v7). Senza approvazione il report di gruppo non si lancia.
- Overlay: `mriqc-pull` riattivato (`paused: "false"`). KEDA pronto, nessun job in coda, nessun pod partito.
- Secret del worker FreeSurfer: aggiornato dall'utente nella pagina Workers e nel file dei segreti dell'overlay.
  Nessun job QUEUED o RUNNING; cancellato `girder-bootstrap`, `diff -k`, `apply -k`; `diff -k` vuoto dopo l'apply.
- L'hash nuovo del Secret riavvia tutto cio' che lo usa, anche MongoDB, RabbitMQ e Keycloak: circa 8 minuti prima di
  avere tutto pronto, quasi tutti per il pull delle immagini sul nodo su cui sono finiti i pod.
- Primo pod FreeSurfer a mano (`freesurfer-pull-v5`, cancellato prima il vecchio Job fallito `freesurfer-pull-first`):
  partito in 40 s, pull di circa 0,4 GB (gli strati della base upstream erano gia' sul nodo; restano 4,9 GB sul disco
  immagini), nessun 401, claim 200, uscita dopo 120 s. Girder ha il manifest **v5** nell'ultimo contatto del worker.
- `freesurfer-pull` resta in pausa: la v4 approvata non corrisponde alla v5 offerta.
- Da fare (utente): Test e Approve di `freesurfer` (v5) e, se serve il report di gruppo, di `mriqc-group` (v3); poi
  togliere la pausa a `freesurfer-pull` nell'overlay (stessa patch di `mriqc-pull`).
- Non verificato: un job vero MRIQC o FreeSurfer dopo il riavvio, login Keycloak dal browser, accesso dall'Ingress.
- FreeSurfer v5: Test e Approve dell'utente; tolta la pausa a `freesurfer-pull` nell'overlay, `kubectl diff -k` con la sola annotazione, `apply -k` senza riavvii degli StatefulSet. `mriqc-group` v3 resta da approvare.

## 2026-12-27: girder da ea408a7 (correzione #89)

- Build nel cluster con `components/build/job.sh` (`COMMIT=ea408a7`, base + girder, emptyDir sul nodo): circa 40 minuti,
  quasi tutti apt e npm. L'immagine porta anche le modifiche server di e2ec6b2 (plugin `girder-homepage` 5.0.27,
  `GET bids_hive/instance`); la nuova app web non e' nell'immagine.
- Overlay: `girder` con tag ea408a7 e digest. Cancellato `girder-bootstrap`, `diff -k` (solo le immagini), `apply -k`;
  rollout di girder e celery-worker riuscito, bootstrap completato in 3 min 23 s, MongoDB e RabbitMQ non riavviati.
- Nessun job QUEUED o RUNNING durante il riavvio.


## 2026-12-27: girder da 589987e (#93, #94), #91, MRIQC max 20

- Build nel cluster con `components/build/job.sh` (`COMMIT` = HEAD 589987e, base + girder, `BUILD_NODE` = worker-5 per
  non disturbare le prove C5 sui worker 1-3): 37 min. Digest `girder:589987e`
  `sha256:15c8de1978008892aa968c591ebfce53d6c615a2db8be89c3b3de6f261ac31c5` (base
  `sha256:edb9eb57f82f950bd3041984d50f06215bfac334cb36986138ef015b78cb32f2`).
- Problema: il contesto di build (1,17 MB) non stava piu' in una ConfigMap (1 MiB). `job.sh` esclude ora anche `web/`
  (nessun Dockerfile la copia).
- #91: `mongod --slowOpSampleRate 0` in `base/mongodb.yaml` e nei tre stack Compose (non riavviati).
- `mriqc-pull`: `maxReplicaCount` da 21 a 20, richieste e limiti gia' in config C.
- Un solo riavvio, senza job attivi: cancellato `girder-bootstrap`, `kubectl diff` (immagine di girder e celery-worker,
  argomenti di MongoDB, `maxReplicaCount`), `apply` del render dell'overlay **senza** gli oggetti `lstai-*` (LST-AI non
  e' ancora da applicare). Girder pronto e bootstrap completato in circa 7 min (pull dell'immagine); RabbitMQ, Keycloak
  e Redis non riavviati.
- #94: `smoke-test.py` e `jobs/s-common/sec.py` non leggono i secret (il server conserva quelli salvati).
  `jobs/s5-logs/s5.py` li leggeva da `GET system/setting`, che ora li nasconde: tolta la ricerca dei secret veri.

## 2026-12-29: a0f4324 (alfa-3) e app nuova su /app

- Build nel cluster (`components/build/job.sh`, `COMMIT=a0f4324`): girder 24 min, mriqc-worker (`BUILD_NODE` worker-5)
  4 min, web 4 min. Digest: `girder` `sha256:adb85287ff26fa7a39a41eaf6abd3933bbb057aa537ff2f1fa4734e67a07eabb`,
  `mriqc-worker:26.1.1` `sha256:2654b2b0e002e1b4ed3bb4cdbe1b9c51f1d88971b74785298b79b3aa1dd5462e`, `web`
  `sha256:de1d3d8c69a87d0507aca98553c62e7892137dba09ac58571bd4c1a24e98f443`. FreeSurfer non ricostruito.
- Nuovo `components/web/`: nginx non root con `web/dist` (build multi-stage), Deployment, Service, Ingress `/app`
  sullo stesso host, NetworkPolicy. Niente log degli accessi (il ritorno OAuth porta il token nella query, #89). CSP
  completa solo in Report-Only; applicata `frame-ancestors 'none'`. `job.sh` ha il nome `web`, con un contesto a
  parte. Il contesto di questa build e' stato preso dalla copia di lavoro (`components/web/` non e' ancora committato:
  ConfigMap `build-ctx-web-a0f4324` creata a mano).
- Il commit a0f4324 toglie `WORKER_TOOLS` dai worker FreeSurfer: l'immagine in uso e' quella vecchia, quindi l'overlay lo rimette
  su `freesurfer-pull` fino alla ricostruzione.
- Senza job attivi: cancellato `girder-bootstrap`, `diff`, `apply` del render senza `lstai-*`. Girder pronto e bootstrap
  completato in circa 4 min. Verificati dopo: `--slowOpSampleRate 0`, 0 "Slow query" nel log di MongoDB, `mriqc-pull`
  in config C (max 20).
- Fumo dal pod di Girder attraverso Traefik: `/app/`, `/app`, `/app/jobs` 200, asset 200 con cache immutabile, asset
  mancante 404, `/api/v1/system/version` 200 dalla stessa origine, `/` (Backbone) 200.
- Dal PC di sviluppo l'ingresso pubblico non risponde (timeout su 443): probabile filtro sugli IP del load balancer.
  Il port-forward su Traefik da' 403 (allowlist: sorgente 127.0.0.1). Per provare:
  `kubectl -n neurogirder port-forward --address 127.0.0.1 svc/girder 18080:8080` e, in `web/`,
  `npx vite build && GIRDER_PROXY=http://127.0.0.1:18080 npx vite preview --host 127.0.0.1 --port 5180`
  (app costruita in locale dallo stesso commit, API del cluster; login con password, non con Keycloak). Provato con
  Chromium senza interfaccia: pagina di login, `#/jobs`, console pulita.
- Primo pod MRIQC a mano (coda vuota) per presentare il manifest nuovo (`mriqc`, `mriqc-group`), poi cancellato.
- Dopo la revisione del componente web: access log spento anche sull'Ingress nginx, CSP con `'wasm-unsafe-eval'`
  (nell'immagine solo dalla prossima build di `web`). Traefik sul cluster: nessun `--accesslog` fra gli argomenti
  (access log spento, predefinito); nei log dei tre pod 0 righe di richieste, 0 `girderToken`, 0 `token=`.

## 2026-12-29: web ricostruita da d44bf2e

- Build nel cluster con `job.sh <overlay> web` dal commit d44bf2e (riproducibile, 9 min): digest
  `sha256:b8697cf70144e6b8f08e0772f5a8ca78d1410b39f2d221dd9383c138559a3710`. Overlay aggiornato e applicato (cambia
  solo l'immagine del Deployment `web`).
- L'annotazione `enable-access-log` dell'Ingress e' solo per ingress-nginx: con `components/traefik`, che sostituisce le
  annotazioni, non compare; li' l'access log e' gia' spento.
- Dal pod di Girder via Traefik: `/app/` e `/app/jobs` 200, `/api/v1/system/version` 200 dalla stessa origine,
  CSP Report-Only con `'wasm-unsafe-eval'`. Subito dopo il rollout un 502 transitorio; passato dopo circa un minuto.

## 2026-12-30: immagine FreeSurfer dal commit 2c2e6e9 (build in corso)

- `job.sh`: per i worker dei tool il contesto contiene solo le loro cartelle (tutto il repository superava il limite
  della ConfigMap); `BUILD_CACHE=<pvc>` usa il volume della cache di buildkitd (`buildkitd` a 0 repliche durante la
  build); `fsGroupChangePolicy: OnRootMismatch` (senza, il cambio di proprietario della cache dura minuti).
- Primo tentativo fallito per disco (cache da 60 GiB con 19 liberi): svuotata la cache di BuildKit (42 GB,
  rigenerabile; le prossime build di girder ripartono senza cache). Secondo tentativo lanciato; a build finita
  riportare `buildkitd` a 1 replica.
- Build riuscita (circa 1 h 15 min con la base da riscaricare): `freesurfer-worker@sha256:1ced9a48…` (commit
  a72a018). `buildkitd` riportato a 1. Overlay: tolto il `WORKER_TOOLS` di ripiego, applicato senza toccare i due
  recon-all in corso. Il worker offre `freesurfer` (v5, impronta nuova) e dieci `fs-*` (v1): servono Test, Assign e
  Approve. Fino ad allora i pod nuovi non prendono i recon-all in coda.
- LST-AI su CPU: `lstai-pull` creato in pausa, con pin su worker-5 e toleration nel solo overlay (label e taint dei
  nodi invariati), immagine `lstai-worker@sha256:ae26e8dc…` (dda3fd0, pull in circa 12 min). Manifest `lstai` v3
  presentato: servono Test e Approve, poi si toglie la pausa.
- Dopo Test e Approve dell'utente (freesurfer v5, lstai v3; i `fs-*` ancora da assegnare e approvare): i due recon-all
  in coda sono partiti sui pod nuovi; `lstai-pull` tolto dalla pausa a mano (annotazione; l'overlay resta in pausa) per
  le prove, variante `a3lst`, un pod alla volta su worker-5 (8 CPU per pod).

## 2026-12-30: keep-alive di uvicorn a 120 s (#99, ed3ead4)

- Applicato alle 13:26 UTC solo il Deployment `girder` (`kubectl diff`: la sola env `UVICORN_TIMEOUT_KEEP_ALIVE`),
  senza upload negli ultimi 5 min. Girder fermo circa 2 min (`Recreate`); i due recon-all e LST-AI in corso hanno
  continuato e rinnovato la lease; il client del batch ha ritentato.
- Prove LST-AI finite: `lstai-pull` rimesso in pausa (come nell'overlay).
