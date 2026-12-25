# Requisiti del cluster Kubernetes per NeuroGirder (alfa)

Aggiornato al 2026-12-25. Documento da passare al sistemista Kubernetes; i dettagli operativi sono in
`deploy/k8s/README.md`, la valutazione dello scaling in `docs/valutazione-keda.md`.

## Cosa viene installato

Il cluster ospita NeuroGirder: Girder 5 con i plugin BIDS Hive, nifti_viewer, bids_import e oauth2, più i worker di calcolo per neuroimaging. I manifest sono in `deploy/k8s/` (kustomize: una base, componenti opzionali, un overlay per installazione). Tutto gira in un namespace, `neurogirder`; KEDA e ingress-nginx stanno nei loro.

| Componente | Tipo | Obbligatorio | Ruolo |
| --- | --- | --- | --- |
| Girder | Deployment, 1 replica | sì | Web, REST, dispatcher dei job (un solo processo consegna i job) |
| MongoDB 7 | StatefulSet | sì | Database di Girder |
| RabbitMQ + celery-worker | StatefulSet + Deployment | sì | Code interne di Girder (copia/cancellazione cartelle, import); stesso nodo di Girder, monta l'assetstore |
| Redis | Deployment | sì | Notifiche di Girder |
| bids-validator worker | Deployment | sì | Validazione BIDS |
| Keycloak + Postgres | componente | consigliato | Login OIDC dei ricercatori |
| dnsmasq | componente | opzionale | DNS interno per `*.neurogirder.internal` |
| Harbor | chart Helm 1.20.0 | sì, interno o esterno | Registry di tutte le immagini |
| Worker MRIQC | componente push o `mriqc-keda` (ScaledJob) | per l'alfa | Controllo di qualità T1w/BOLD |
| Worker FreeSurfer, LST-AI | componenti | dopo | recon-all e lesioni; mai provati su Kubernetes |

I worker non toccano MongoDB né l'assetstore: parlano solo con la REST di Girder, con un token per job.

## Kubernetes, distribuzione e nodi

Serve Kubernetes 1.34–1.36 se si usa KEDA 2.21.2; i manifest sono stati provati solo su 1.37 (minikube).

**Stato delle prove**: su minikube girano Girder, Keycloak, Harbor e il worker MRIQC push (un job alla volta). Non sono mai stati eseguiti su un cluster: `mriqc-keda`, i worker pull su Kubernetes, FreeSurfer, LST-AI e `build.sh --push`.

- **Distribuzione**: kubeadm è il caso provato. Su RKE2 o k3s lo script `coredns-forward.sh` non va usato così: l'inoltro DNS va fatto come prevede la distribuzione.
- **CPU**: amd64 con AVX, richiesto da MongoDB 7. Su macchine virtuali il flag AVX deve essere esposto al guest.
- **Pod Security**: il namespace usa il profilo `restricted`; i pod girano come non-root, senza privilegi.
- **Runtime**: containerd, con la CA interna di Harbor installata su ogni nodo (vedi Registry).
- **Accesso per l'installazione**: `kubectl` con permessi di cluster-admin per CRD (KEDA), namespace, NetworkPolicy e PV; `helm` per Harbor e KEDA; `docker` sulla macchina che costruisce e carica le immagini.

## Dimensionamento dei nodi

Il collo di bottiglia è la RAM dei nodi di calcolo: ogni pod MRIQC chiede 16 GiB, perché un T1w a 0,8 mm di ds004199 è andato in OOM a 11 GiB.

| Carico | CPU | Memoria richiesta / limite | Note |
| --- | --- | --- | --- |
| Girder | — | 384Mi / 2Gi | Stesso nodo di celery-worker (volume dell'assetstore condiviso) |
| MongoDB | — | 384Mi / 1,5Gi | |
| Keycloak + Postgres | — | 640Mi / 2Gi | |
| bids-validator | — | 128Mi / 3Gi | |
| RabbitMQ | — | 256Mi / 1Gi | |
| celery-worker | — | 256Mi / 1Gi | Stesso nodo di Girder |
| Redis | — | 32Mi / 256Mi | |
| MRIQC (push, 1 pod) | 2 (limite 4) | 6Gi / 16Gi | Un job alla volta |
| MRIQC con KEDA (per pod) | 2 (request = limit) | 16Gi / 16Gi | Fino a 4 pod: 8 CPU, 64Gi |
| FreeSurfer, LST-AI (per pod) | 2–4 | 8Gi / 16Gi | Mai provati su Kubernetes |

Proposta per l'alfa:

La separazione fra nodo piattaforma e nodi di calcolo non è imposta dai manifest (nessun nodeSelector né taint): se serve, va aggiunta. Il conto non include Harbor e KEDA.

- **Piattaforma**: un nodo da almeno 4 CPU e 16 GiB per Girder, MongoDB, RabbitMQ, Redis, Keycloak e validator, con margine per i picchi.
- **Calcolo**: due nodi da 16 CPU e 64 GiB. Un nodo regge 3 pod MRIQC (l'allocatable è sotto 64 GiB); due nodi reggono i 4 pod. Stima ottimistica, da misurare: circa 22 soggetti l'ora e 9 ore per 190 T1w, ricavate da 11 minuti per job misurati su un pod da 4 CPU (con 2 CPU sarà più lento).
- **Disco effimero** (limiti): MRIQC 15Gi, validator 20Gi, FreeSurfer 30Gi, LST-AI 20Gi più 2Gi di `/dev/shm`.

## Rete

> **RKE2 (per esempio su OpenStack).** Al posto di ingress-nginx si usa il componente `traefik` (Ingress su
> `rke2-traefik`, whitelist con `ipAllowList`); dnsmasq e il suo LoadBalancer non servono (nomi via DNS
> dell'istituto o `/etc/hosts`, `hostAliases` nei pod); la StorageClass si imposta nell'overlay (Cinder `Retain`)
> anche senza una di default. Dietro un load balancer TCP senza PROXY protocol Traefik non vede l'IP del client:
> la barriera vera è `allowed_cidrs` sul load balancer, da configurare prima di installare Harbor. Dettagli in
> `deploy/k8s/README.md`, sezione "RKE2 (e.g. OpenStack)", e nella guida (Install → Kubernetes).

Il traffico entra solo dall'Ingress in HTTPS, filtrato per IP sorgente; dentro il namespace NetworkPolicy deny-by-default.

- **Ingress controller**: ingress-nginx nel namespace `ingress-nginx`, con `externalTrafficPolicy: Local` (serve l'IP reale del client per la whitelist) e `--default-ssl-certificate=neurogirder/tls`. ingress-nginx non è più mantenuto upstream: va verificata la compatibilità con la versione del cluster, o concordato un sostituto.
- **IP dell'Ingress**: va noto prima dell'installazione, perché entra nei certificati e in dnsmasq.
- **CNI**: deve applicare le NetworkPolicy (Calico, Cilium o equivalente; flannel da solo no).
- **LoadBalancer**: per dnsmasq (porta 53) serve un Service LoadBalancer, per esempio MetalLB; NodePort non va bene.
- **Rete dei pod**: il CIDR reale (nei manifest d'esempio `10.244.0.0/16`) va nelle regole di accesso.
- **Whitelist**: gli IP dei ricercatori al posto del segnaposto `192.0.2.1/32`. Prima di caricare dati si prova un 403 da un IP non ammesso.
- **Firewall** davanti al cluster: 443 verso l'Ingress e 53 verso dnsmasq, aperti solo agli IP ammessi (ricercatori, nodi, macchina di build, worker remoti), non a tutti.
- **Whitelist di Harbor** (`HARBOR_ALLOW`): il CIDR dei nodi e l'IP della macchina che carica le immagini; senza, i pull ricevono 403.
- **Traffico in uscita**: i worker pull fuori dal cluster devono raggiungere Girder in HTTPS; dal cluster non serve uscita verso Internet, salvo per scaricare le immagini una volta.

## Storage

Serve una StorageClass di default con volumi ReadWriteOnce; l'assetstore deve stare sullo stesso nodo di Girder e celery-worker, che lo montano entrambi.

| Volume | Dimensione | Note |
| --- | --- | --- |
| Assetstore Girder | 500Gi (overlay d'esempio; base 50Gi) | Girder rifiuta gli upload con meno di 10 GB liberi; i derivati crescono con i tool (stima per MRIQC: 2–5 GB per circa 190 immagini) |
| MongoDB | 5Gi | |
| Keycloak (Postgres) | 2Gi | |
| RabbitMQ | 1Gi | |
| FreeSurfer (scratch) | 20Gi | Solo con il componente FreeSurfer |
| Harbor registry | da fissare prima dell'installazione | Il default di prova (20Gi) è troppo poco: LST-AI da solo pesa circa 19 GB |
| Harbor database, redis, jobservice | 2Gi, 1Gi, 1Gi | |

- Il componente `local-storage` (PV `hostPath`) va bene solo per un cluster di un nodo: non mette node affinity.
- Un PV statico non si ridimensiona sul posto: le dimensioni vanno decise prima.
- Backup: MongoDB e assetstore vanno salvati insieme (i file dell'assetstore senza il database non si ricostruiscono).

## Registry e immagini

Le immagini dell'applicazione si scaricano da Harbor, nel progetto `neurogirder`. Fanno eccezione i chart Helm e le loro immagini: Harbor (`helm.goharbor.io`) e KEDA arrivano da registry pubblici, salvo copiarli prima.

- **Harbor**: esterno (serve il progetto `neurogirder` e un robot di sola lettura per i pull) oppure quello del componente, chart 1.20.0.
- **Nodi**: devono risolvere `harbor.neurogirder.internal` e fidarsi della CA interna in containerd (`/etc/containerd/certs.d/<harbor>/ca.crt`). Il nome va in `/etc/hosts` e non nel DNS del cluster, perché i primi pull avvengono prima che dnsmasq esista. È un passo del sistemista: `prepare-node.sh` prepara solo le cartelle di `local-storage`.
- **Caricamento**: dalla macchina di build con un account Harbor che può scrivere; `build.sh --push` carica le immagini del progetto e le dipendenze base, il resto si carica a mano.

| Immagine | Dimensione | Caricata da |
| --- | --- | --- |
| lstai-worker | circa 19 GB | a mano (solo con LST-AI) |
| mriqc-worker | circa 4,4 GB | a mano |
| girder | circa 2,3 GB | `build.sh --push` |
| mongo 7.0 | 875 MB | `build.sh --push` |
| bids-validator-worker | 267 MB | `build.sh --push` |
| rabbitmq | 176 MB | `build.sh --push` |
| redis | 40 MB | `build.sh --push` |
| dnsmasq | 9 MB | `build.sh --push` |
| postgres, keycloak | non misurate | `build.sh --push` |
| freesurfer-worker | non misurata (diversi GB) | a mano (solo con FreeSurfer) |
| KEDA (3 immagini, progetto `kedacore`) | non misurate | a mano (solo con KEDA) |

## TLS, nomi e login

Dall'esterno tutto è in HTTPS con una CA interna generata da `gen-secrets.sh`; il TLS termina all'Ingress. Il traffico interno (per esempio Girder verso i worker push) è HTTP in chiaro, limitato dalle NetworkPolicy.

| Nome | Punta a | Usato da |
| --- | --- | --- |
| `girder.neurogirder.internal` | IP dell'Ingress | ricercatori, worker remoti |
| `keycloak.neurogirder.internal` | IP dell'Ingress | browser e Girder (stesso nome, così l'issuer coincide) |
| `harbor.neurogirder.internal` | IP dell'Ingress | nodi, macchina di build |

- **Chi deve fidarsi della CA**: i nodi (containerd), la macchina di build (`/etc/docker/certs.d/<harbor>/`), i browser e i sistemi dei ricercatori, i worker remoti (`REQUESTS_CA_BUNDLE`), l'operator KEDA.
- **Risoluzione dei nomi**: per i ricercatori split DNS verso dnsmasq oppure `/etc/hosts`; nel cluster CoreDNS inoltra la zona a dnsmasq.
- **Cambio dell'IP dell'Ingress**: richiede certificati nuovi e la redistribuzione di `ca.crt`; va evitato.
- **Keycloak**: realm, client OIDC, utenti, account Girder e impostazioni oauth si creano a mano dopo l'installazione (`kcadm`, passi nel README); i manifest non li creano. Se l'istituto ha già un IdP OIDC, il plugin oauth2 può puntare a quello: da concordare.
- **Alternativa**: se l'istituto ha una sua PKI o cert-manager, i certificati possono venire da lì; i manifest oggi leggono il segreto `tls` generato da `gen-secrets.sh`.

## KEDA (scaling dei worker MRIQC)

KEDA serve solo con il componente `mriqc-keda`: crea un pod MRIQC per ogni job in coda, fino a 4, e zero pod a coda vuota.

- **Versione**: chart 2.21.2, compatibile con Kubernetes 1.34–1.36. Con un'altra versione del cluster va scelta la release di KEDA corrispondente.
- **Immagini**: le tre di KEDA copiate in Harbor, progetto `kedacore`.
- **CA**: l'operator deve fidarsi della CA interna, perché interroga Girder in HTTPS (`certificates.operator.caDirs: [/custom/ca/internal]` nei values del chart).
- **Permessi**: l'operator KEDA legge Secret in tutto il cluster; se la policy dell'istituto non lo ammette, va limitato con il suo RBAC o con `watchNamespace` (da verificare).
- **Coda**: lo ScaledJob legge `GET /bids_hive/workers/queue` con un segreto dedicato (`MRIQC_PULL_SECRET`).
- **Avvio**: lo ScaledJob parte in pausa. Si toglie la pausa solo dopo aver approvato in Girder i manifest `mriqc` e `mriqc-group`, altrimenti i job in coda generano pod inutili.
- **Alternativa senza KEDA**: un solo worker MRIQC push, un job alla volta.

## Sicurezza e dati clinici

Per l'alfa il cluster ospita solo dati sintetici o pubblici (ds004199), nessun dato clinico dell'istituto (`docs/deploy-test.md` §5). I requisiti sotto valgono comunque, perché il passaggio a dati reali sarà una decisione successiva.

- **Rete**: nessun servizio esposto fuori dall'Ingress; RabbitMQ, MongoDB, Redis e Postgres solo interni.
- **Segreti**: generati da `gen-secrets.sh` in `overlays/<nome>/` (git-ignorato) e caricati come Secret. Quella cartella va custodita e copiata intera. Lo script rigenera solo ciò che manca: lanciato senza la cartella completa (per esempio da un'altra macchina) crea password e CA nuove e scollega Girder da MongoDB.
- **Cifratura a riposo**: da concordare per i volumi dell'assetstore e di MongoDB (disco cifrato o StorageClass cifrata).
- **Backup** di MongoDB e assetstore, nello stesso perimetro dei dati.
- **Log**: l'obiettivo è che i processi registrino solo ID Girder e le etichette `sub-`/`ses-` compaiano solo nel log del job e dei derivati; va verificato sul cluster (testi di eccezione, log di accesso). I log del cluster non vanno inviati a servizi esterni.
- **Audit**: utile l'audit log dell'API server per chi accede ai Secret del namespace.

## Checklist prima dell'installazione

- [ ] Kubernetes 1.34–1.36 (con KEDA 2.21.2), nodi amd64 con AVX
- [ ] Un nodo piattaforma (4 CPU, 16 GiB) e due nodi di calcolo (16 CPU, 64 GiB)
- [ ] ingress-nginx con `externalTrafficPolicy: Local`, IP dell'Ingress assegnato (su RKE2: Traefik, `allowed_cidrs` e PROXY protocol sul load balancer)
- [ ] CNI che applica le NetworkPolicy
- [ ] LoadBalancer per dnsmasq (porta 53), se si usa dnsmasq
- [ ] StorageClass di default (o impostata nell'overlay); assetstore da 500Gi sul nodo di Girder
- [ ] Harbor (esterno o interno) con progetto `neurogirder`, registry dimensionato per oltre 30 GB di immagini
- [ ] `/etc/hosts` e CA interna in containerd su ogni nodo
- [ ] Inoltro di `neurogirder.internal` da CoreDNS a dnsmasq
- [ ] Whitelist degli IP dei ricercatori e CIDR reale dei pod
- [ ] Firewall: 443 e 53 aperti solo agli IP ammessi; `HARBOR_ALLOW` con nodi e macchina di build
- [ ] Accesso cluster-admin, `helm`, `docker` sulla macchina di build

## Domande per l'esperto

- Quale distribuzione e versione di Kubernetes, e quale CNI?
- ingress-nginx è accettabile, o c'è un controller standard dell'istituto?
- Che StorageClass c'è, è cifrata, e chi fa i backup?
- Harbor esiste già nell'istituto, o lo installiamo noi?
- C'è una PKI o cert-manager da usare al posto della CA interna?
- C'è un IdP OIDC dell'istituto da collegare al posto di Keycloak?
- Le policy ammettono un operator (KEDA) che legge Secret in tutto il cluster?
