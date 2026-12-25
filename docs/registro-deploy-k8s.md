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
