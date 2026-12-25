# Deploy di test sul cluster Kubernetes

Pratiche da seguire quando proveremo l'alfa sul cluster (voce #59 di `docs/piano-alfa.md` §7). I manifest stanno
in `deploy/k8s/` e si provano prima su minikube. Qui ci sono solo le scelte e i controlli: comandi e file sono nel
README di `deploy/k8s/`. **IP, hostname reali, password e token non vanno scritti in questo file né in nessun file
versionato**: si usano i segnaposto `<IP_CLUSTER>`, `<IP_RICERCATORE>`.

## 1. Ipotesi

- **Harbor** è già presente nel cluster e contiene tutte le immagini (progetto `neurogirder`). I nostri manifest
  non lo installano: puntano al registry con un `imagePullSecret`.
- **Nessun dominio pubblico.** I servizi hanno nomi interni sotto `neurogirder.internal` (`.internal` è riservato
  agli usi privati; non usare `.local`, che va in conflitto con mDNS):
  `girder.neurogirder.internal`, `keycloak.neurogirder.internal`, `harbor.neurogirder.internal`.
- **Keycloak** nel cluster, con il suo database interno.

## 2. DNS dentro il cluster (dnsmasq)

- Un Deployment `dnsmasq` (una replica) che risponde **solo** per la zona `neurogirder.internal`: tutti i nomi
  puntano all'IP dell'Ingress. Nessuna ricorsione per altri domini (`no-resolv`, nessun `server=`): un resolver
  aperto su internet viene usato per attacchi di amplificazione.
- **CoreDNS** inoltra a dnsmasq solo quella zona (blocco `neurogirder.internal:53 { forward . <ClusterIP dnsmasq> }`),
  così Girder raggiunge Keycloak con lo stesso nome che usa il browser e la verifica dell'issuer OIDC regge.
- **I nodi** devono risolvere Harbor per scaricare le immagini prima che i pod (e quindi dnsmasq) esistano: sui nodi
  resta una riga in `/etc/hosts` per `harbor.neurogirder.internal`, oppure systemd-resolved con il DNS diviso, e la
  CA di Harbor va installata in containerd su ogni nodo (`/etc/containerd/certs.d/harbor.neurogirder.internal/ca.crt`,
  vedi `deploy/k8s/prepare-node.sh`). Se dnsmasq è giù, il cluster deve poter ripartire comunque.
- Esposizione verso l'esterno: Service `LoadBalancer` o `NodePort` su 53/UDP e 53/TCP, **limitato agli IP ammessi**
  (sezione 3). È un punto unico di guasto: per l'alfa è accettabile. dnsmasq e Ingress possono avere IP esterni
  diversi: in quel caso i segnaposto sono due (`<IP_DNS>` per il DNS dei client, `<IP_INGRESS>` a cui puntano i nomi).

## 3. Accesso solo dall'IP pubblico del ricercatore

Regola esplicita: al cluster si collega solo `<IP_RICERCATORE>/32`. La regola va messa **su più livelli**, perché
un livello solo che salta espone tutto:

1. **Firewall della rete o del provider** davanti al cluster: in ingresso solo da `<IP_RICERCATORE>/32`, solo sulle
   porte 443 (Ingress) e 53 (dnsmasq). Niente 80 se non per il redirect a 443; niente porte di Mongo, RabbitMQ,
   Redis, API Kubernetes (6443: solo da chi amministra, mai da internet), NodePort sparsi.
2. **Ingress**: `nginx.ingress.kubernetes.io/whitelist-source-range: <IP_RICERCATORE>/32,<CIDR_POD>`, con
   `externalTrafficPolicy: Local` sul Service dell'Ingress, altrimenti il controller vede l'IP del nodo e non quello
   del client e la regola non funziona. **La rete dei pod va ammessa**: worker → Girder e Girder → Keycloak passano
   dall'Ingress (stesso nome e stessa CA del browser), e con il solo IP del ricercatore riceverebbero 403.
3. **Service dnsmasq**: `loadBalancerSourceRanges: [<IP_RICERCATORE>/32]` (o regola del firewall equivalente).
4. **NetworkPolicy** nel namespace: tutto negato per default; ammessi solo: controller Ingress → Girder e Keycloak;
   Girder → Mongo, Redis, RabbitMQ, worker push; worker e Girder → controller Ingress (per raggiungere Girder e
   Keycloak con i nomi pubblici); celery-worker → Mongo, RabbitMQ, Redis e API di Girder; Job di bootstrap → Mongo e
   Girder; Keycloak → il suo database; tutti → DNS (CoreDNS) in uscita; ingresso a dnsmasq su 53/UDP e TCP. L'elenco
   applicato è in `deploy/k8s/base/` (NetworkPolicy). Verificare che il CNI del cluster applichi le NetworkPolicy
   (alcuni non lo fanno).

Attenzione: un IP pubblico domestico può cambiare (IP dinamico) o essere condiviso (CGNAT, rete dell'istituto con un
solo IP in uscita: allora "solo il mio IP" vuol dire "tutto l'istituto"). Controllarlo prima, e aggiornare la regola
sui livelli 1-3 insieme.

### Prova dal PC del ricercatore

- DNS diviso: solo `neurogirder.internal` va a `<IP_CLUSTER>`, il resto del traffico DNS resta com'è.
  Con systemd-resolved: un file in `/etc/systemd/resolved.conf.d/` con `DNS=<IP_CLUSTER>` e
  `Domains=~neurogirder.internal` (oppure `resolvectl dns`/`domain` sull'interfaccia, temporaneo).
- CA interna installata nel sistema e nel browser; per il client Python `REQUESTS_CA_BUNDLE=<ca.crt>`.
  **Mai** `verify=False`, `--insecure` o HTTP in chiaro, nemmeno "solo per provare".
- Controlli, nell'ordine:
  1. `resolvectl query girder.neurogirder.internal` → IP dell'Ingress;
  2. da un IP **diverso** (telefono in 4G): connessione rifiutata su 443 e 53 (la regola funziona davvero);
  3. `curl --cacert ca.crt https://girder.neurogirder.internal/api/v1/system/version`;
  4. login web via Keycloak (richiede `python-keycloak` nell'immagine di Girder: oggi manca, voce aperta), login con
     token da `girder-bids`;
  5. un worker pull remoto (se previsto) con lo stesso DNS e la stessa CA.

## 4. Prima del deploy

- Immagini: build dal commit da provare, tag con lo SHA del commit (mai `latest`), push in Harbor; annotare i digest.
- Segreti generati sul momento (password admin non di default: `bootstrap_girder.py` la rifiuta), come `Secret`
  da file `.env` locali esclusi da git; licenza FreeSurfer come `Secret`, mai nell'immagine.
- Mongo con autenticazione; RabbitMQ con password non di default; Redis non esposto.
- Certificati della CA interna con i tre nomi come SAN e `<IP_CLUSTER>` come SAN di riserva.
- Keycloak: `KC_HOSTNAME` stabile, issuer e redirect URI con i nomi, mai con l'IP; CA interna montata in Girder per
  la verifica dell'issuer (apertura di S1).
- Una sola replica di Girder (dispatcher dei job); `DIADEMA_DISPATCHER=0` su ogni altro processo Girder.
- Storage: PVC per assetstore (condiviso fra Girder e celery-worker), Mongo, Keycloak DB; classe di storage e backup
  annotati. Spazio stimato per i dati di test (sezione 6) più i derivati.
- Limiti di upload (`proxy-body-size`) e timeout dell'Ingress adatti a file NIfTI grandi e a upload lunghi.

## 5. Durante e dopo

- Dati: **solo sintetici o pubblici con licenza che lo permette** (sezione 6). Nessun dato clinico dell'istituto sul
  cluster di test.
- Log: controllare che non contengano identificativi oltre a `sub-`/`ses-` dove previsto.
- Prova di ripartenza: cancellare il pod di Girder durante un job e verificare che lease e reaper recuperino il job.
- Alla fine: utenti di prova rimossi, token revocati, regola del firewall ristretta o chiusa, dati di test cancellati o
  annotati come da tenere.
- Lezioni nel README di `deploy/k8s/` e in `docs/lezioni-worker.md`; guida (`guide/`) aggiornata per la parte admin.

## 6. Suite di test su circa cento soggetti

Proposta completa in [`suite-test-alfa.md`](suite-test-alfa.md) (ricercatore, 2026-12-25). In breve:

- **FOMO non come dataset principale**: licenza CC BY-NC-SA con fonti a licenze proprie (OASIS con DUA che vieta
  la condivisione), accesso con nome ed email (lo accetta solo l'utente), non BIDS (`sub_10/ses_1/t1.nii.gz`, senza
  JSON), riorientato e in parte skull-stripped, nessuna lesione SM. Solo come prova negativa di import (20 soggetti).
- **Dati** (dataset principale **ds004199**, scelto dall'utente il 2026-12-25): A) 100 soggetti di OpenNeuro ds004199 (CC0, T1w+FLAIR, BIDS, ~2,4 GB); B) 30 soggetti di MR-ART ds004173
  (CC0, T1w con punteggi di qualità dei neuroradiologi: riferimento per QC e MRIQC); C) circa 10 pazienti SM con
  licenza CC BY per LST-AI, da convertire in BIDS. Da verificare: defacing di ds004199, licenza del set SM.
- **Livelli**: L0 infrastruttura, L1 import, L2 calcolo (con ripartenze, annullamento, KEDA, equivalenza con la CLI
  misurata contro la variabilità CLI-CLI), L3 conformità BIDS dei derivati, L4 coorte/viewer/QC/client, L5 permessi
  e sicurezza, L6 usabilità (SUS), L7 misure per il paper.
- **Vincoli**: MRIQC solo sulle T1w (non accetta FLAIR); un worker push fa un job alla volta, per parallelizzare
  servono i worker pull con KEDA; FreeSurfer e LST-AI su k8s non ancora provati; 50 GiB di assetstore bastano per la
  suite ma non per recon-all sui 100; GPU non indispensabile.
- **Versione minima (un giorno)**: rete/TLS/Keycloak → import di 20 soggetti con difetti seminati → un job per tool,
  batch MRIQC sui 20 con un pod ucciso e un annullamento → validità BIDS dei derivati, client, viewer, permessi →
  di notte MRIQC sui 100, il giorno dopo esiti e confronto con la CLI su 3.
