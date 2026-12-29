# Costruire le immagini nel cluster

Con un upload lento, `docker push` da casa non è praticabile. Qui un pod BuildKit nel cluster costruisce le immagini:
dalla macchina dello sviluppatore partono solo i file copiati dai Dockerfile (pochi MB), le immagini base le scarica
il datacenter e il push verso Harbor resta nella rete del cluster, senza Traefik né load balancer per i blob.

Due modi, sullo stesso namespace e con le stesse NetworkPolicy:

- **Job autonomi** (`components/build/job.sh`, consigliato per le build lunghe): un Job per immagine; avviato il Job,
  il PC puo' disconnettersi. Vedi [Job autonomi](#job-autonomi).
- **Builder interattivo** (`build.sh --cluster`): il flusso `kubectl exec` dal PC resta aperto per tutta la build e
  cade (websocket 1006) se un kube-apiserver riparte.

> **Stato (2026-12-26).** Interattivo: build e push riusciti per validator (28 s), MRIQC (3 min) e LST-AI (25 min).
> Job: build e push riusciti per dnsmasq, mongo, redis, rabbitmq, postgres, keycloak e freesurfer-worker; girder
> lentissimo per il `chown -R` finale del Dockerfile (oltre 40 min fermo a quel passo), tolto dal Dockerfile: la build
> completa con il Dockerfile nuovo dura 7 min.

## Come funziona

| Pezzo | Dove |
|---|---|
| Pod `buildkitd-0` (BuildKit rootless), cache su volume da 60Gi | namespace `neurogirder-build`, `deploy/k8s/components/build/buildkit.yaml` |
| Builder buildx `neurogirder` (driver `remote`, `kube-pod://`: passa da `kubectl exec`) | macchina dello sviluppatore |
| Credenziali di push | interattivo: configurazione di Docker del client, passate con la sessione buildx. Job: Secret `harbor-push` |
| `harbor.neurogirder.internal` dentro il pod | `hostAliases` → ClusterIP di `harbor-core`, in HTTP |
| Token di Harbor | lo chiede il client a `https://harbor.neurogirder.internal/service/token` (poche centinaia di byte) |

I nomi delle immagini non cambiano: i nodi le tirano da `harbor.neurogirder.internal/neurogirder/...` come prima.
Il traffico fra builder e `harbor-core` è in chiaro nella rete dei pod, come quello fra Traefik e `harbor-core`.

## Prerequisiti

- `docker` con il plugin `buildx`, `kubectl`, il kubeconfig del cluster.
- La macchina risolve `harbor.neurogirder.internal` e raggiunge Harbor sulla 443 (servono login e token).
- Docker si fida della CA interna per il `docker login`: `ca.crt` dell'overlay copiata in
  `/etc/docker/certs.d/harbor.neurogirder.internal/ca.crt`.
- Harbor installato, progetto privato `neurogirder`, overlay con `certs/ca.crt`.
- Cluster con kube-controller-manager funzionante e una StorageClass per il volume (qui `csi-cinder-sc-delete`).
- Quota di volumi: altri 60Gi.
- I nodi possono creare user namespace senza privilegi (vedi [Problemi noti](#problemi-noti)).

## Comandi

Dalla radice del repository, con `export KUBECONFIG=<kubeconfig del cluster>`.

Una sola volta:

```bash
# 1. il builder puo' entrare in harbor-core (tocca il namespace harbor: lo applica chi amministra il cluster)
kubectl apply -f deploy/k8s/components/build/harbor-netpol.yaml
# 2. robot con push, valido 30 giorni, e docker login (usa la password di admin di Harbor)
deploy/k8s/components/build/harbor-robot-push.sh <overlay>
```

A ogni build:

```bash
deploy/k8s/components/build/builder.sh up
REGISTRY=harbor.neurogirder.internal/neurogirder OVERLAY=<overlay> deploy/k8s/build.sh --cluster
# immagini dei tool, solo quando servono
REGISTRY=harbor.neurogirder.internal/neurogirder OVERLAY=<overlay> deploy/k8s/build.sh --cluster mriqc-worker
deploy/k8s/components/build/builder.sh down    # libera CPU e memoria, la cache resta
```

`build.sh --cluster` senza argomenti costruisce girder (passando da `girder-base`, caricata anch'essa in Harbor),
l'app web, il validator e dnsmasq, e copia le immagini infrastrutturali (mongo, redis, rabbitmq, postgres, keycloak): sorgente
fissata per digest, stesso nome e tag degli overlay, solo `linux/amd64`. Il digest dell'indice in Harbor non è
quello del registry pubblico.

Per provare il builder senza Harbor né credenziali:

```bash
docker buildx build --builder neurogirder --output type=cacheonly -f bids-validator-worker/Dockerfile .
```

## Verifica

```bash
kubectl -n neurogirder-build get pod,pvc          # buildkitd-0 Running 1/1, volume Bound
docker buildx inspect neurogirder                 # Status: running
docker buildx imagetools inspect harbor.neurogirder.internal/neurogirder/girder:<tag>   # solo il manifest
```

(`imagetools` va lanciato con `SSL_CERT_FILE=deploy/k8s/overlays/<overlay>/certs/ca.crt`.) Il log della build si vede
nel terminale; il log del pod con `kubectl -n neurogirder-build logs -f buildkitd-0`.

## Job autonomi

Il PC crea due oggetti ed esce: la ConfigMap `build-ctx-<commit>` (`git archive` compresso senza `guide/`, `docs/`,
`trame-app/`, `web/`, poco meno di 1 MiB; oltre 1 MiB lo script si ferma; per `web` una ConfigMap a parte
`build-ctx-web-<commit>` con `web/`, `components/web/` e i web client dei plugin) e un Job `build-<nome>-<commit>` che usa la stessa
immagine rootless di `buildkitd-0` con `buildctl-daemonless.sh`. Il contesto viene dal commit (`COMMIT=`, predefinito
`HEAD`): le modifiche non committate non entrano.

Il Job carica su `harbor-core:80/neurogirder/...`. Con quel nome (il `CORE_URL` interno) Harbor indica un realm del
token in http (`http://harbor-core:80/service/token`), quindi anche il login resta nel cluster; col nome pubblico il
realm sarebbe `https` sulla 443, che dal pod non esiste. I repository sono gli stessi che i nodi tirano.

Una volta (e a ogni scadenza, 7 giorni; per rifarlo cancellare prima il robot `push-job` in Harbor), dopo
`builder.sh up` e `harbor-netpol.yaml`:

```bash
deploy/k8s/components/build/harbor-robot-push.sh <overlay> --secret   # password di admin da .harbor-admin
```

Build (un Job per nome, in parallelo sui nodi; `girder` fa `girder-base` e poi `girder`):

```bash
deploy/k8s/components/build/job.sh <overlay> girder web bids-validator-worker dnsmasq \
    mongo redis rabbitmq postgres keycloak
deploy/k8s/components/build/job.sh <overlay> freesurfer-worker      # anche mriqc-worker, lstai-worker
kubectl -n neurogirder-build get job                                # Complete 1/1
kubectl -n neurogirder-build logs -f job/build-girder-<commit>      # interromperlo non ferma la build
```

- `NOPUSH=1` costruisce senza caricare e senza segreto (per `girder` si ferma alla base).
- `backoffLimit: 2`, limite di 6 ore. Senza cache condivisa: ogni tentativo riparte da zero.
- MRIQC, FreeSurfer e LST-AI usano un volume Cinder effimero (60, 80, 60 GiB, serve quota), cancellato col pod:
  dopo un Job concluso restano finche' non si cancella il Job. Le altre immagini usano il disco del nodo.
- Rilanciare un nome gia' concluso sostituisce il Job; uno in corso non viene toccato.
- `job.sh` non tocca i tag dell'overlay: quando i Job di girder, web, validator e dnsmasq dello stesso commit sono
  `Complete` (`--tag-only` mette lo stesso tag a tutti e quattro), `TAG=<commit> OVERLAY=<overlay> REGISTRY=<harbor>/neurogirder deploy/k8s/build.sh --tag-only`.
- Un tentativo fallito lascia il suo pod e il suo volume effimero finche' non si cancella il Job: FreeSurfer puo'
  arrivare a 3 x 80 GiB di quota.
- Pulizia: `kubectl -n neurogirder-build delete job --all` e `delete configmap build-ctx-<commit>`.

### Sicurezza

- I `RUN` dei Dockerfile **non sono isolati** da BuildKit (`--oci-worker-no-process-sandbox`, stesso utente): una
  dipendenza malevola puo' leggere il segreto di push e, avendo uscita verso internet, portarlo fuori.
- Il Secret `harbor-push` (solo in `neurogirder-build`) puo' sovrascrivere qualunque tag del progetto `neurogirder`,
  compresi quelli che i nodi eseguono; lo legge anche chi puo' leggere Secret o creare pod nel namespace.
  Finite le build: `kubectl -n neurogirder-build delete secret harbor-push` e robot cancellato in Harbor.
- Seccomp e AppArmor `Unconfined` (richiesti da BuildKit rootless), nessun token di ServiceAccount, uscita limitata
  come per il builder (niente reti private, salvo `harbor-core:8080`).

## Aggiornamenti

1. Commit delle modifiche: il tag è il commit corto e con l'albero sporco `--cluster` si ferma (oppure `TAG=<tag>`).
2. `builder.sh up`, `build.sh --cluster`, `builder.sh down`. La cache rende veloci le build successive.
3. `kubectl -n neurogirder delete job girder-bootstrap` e `kubectl apply -k deploy/k8s/overlays/<overlay>`
   (il file `tag/` dell'overlay lo scrive `build.sh`).

Robot scaduto: cancellare il robot `push` in Harbor e rilanciare `harbor-robot-push.sh`; `docker logout
harbor.neurogirder.internal` toglie le credenziali dal client. Per cambiare versione di BuildKit si aggiorna il
digest in `buildkit.yaml`. `builder.sh delete` toglie namespace, cache, builder e la NetworkPolicy in `harbor`.

## Problemi noti

| Sintomo | Causa e rimedio |
|---|---|
| Lo StatefulSet non crea `buildkitd-0`, nessun evento | kube-controller-manager non attivo: problema del control plane, non del builder |
| Il pod va in `CrashLoopBackOff` con `operation not permitted` / `newuidmap` | Ubuntu 24.04 limita gli user namespace (`kernel.apparmor_restrict_unprivileged_userns=1`). Decide chi amministra i nodi: sysctl a 0 sui worker. Non servito su RKE2 con Ubuntu 24.04 (2026-12-26) |
| Push: `i/o timeout` o `connection refused` verso `harbor-core` | manca `harbor-netpol.yaml`, oppure il Service è stato ricreato: rilanciare `builder.sh up` |
| Push: errore verso `harbor.neurogirder.internal:443` dal pod | Harbor ha risposto con un URL `https`: dal builder interattivo il token lo chiede il client (provato); i Job caricano su `harbor-core:80` |
| `401 Unauthorized` sul token | manca il `docker login` o il robot è scaduto |
| `x509: certificate signed by unknown authority` sul token | `certs/ca.crt` dell'overlay non è la CA di Harbor |
| `no space left on device` | volume della cache pieno: `docker buildx prune --builder neurogirder`, oppure allargare il PVC (FreeSurfer e LST-AI: strati di molti GB, riusciti con 60 e 80 GiB) |
| Docker Hub `429 Too Many Requests` | limite degli accessi anonimi: riprovare più tardi |

## Altri cluster

Sono specifici del cluster solo: la StorageClass in `buildkit.yaml`, il Service `harbor-core` nel namespace `harbor`
(chart ufficiale, `expose.type=ingress`), le etichette usate dalle NetworkPolicy, il nome di Harbor. Le reti private
sono escluse dall'uscita del builder: se i mirror di apt, pip o npm sono interni, va aggiunta una regola.
