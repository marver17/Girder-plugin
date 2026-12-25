# Federazione fra istituti: Samply.Beam, alternative, raccomandazione, piano di prova

Ricerca del 2026-12-25. Legenda: **[V]** letto nella fonte citata; **[S]** solo riassunto di un motore di ricerca (da confermare); **[C]** conoscenza pregressa, non ricontrollata; **[D]** mia deduzione.

## 0. Conclusione
- **Beam: non ora.** È un buon *trasporto* fra siti, non un orchestratore. Con un hub nostro, gestito dal PI, un connettore di sito in HTTPS uscente (il modello dei worker pull) dà già "nessuna porta aperta al sito" senza Vault né broker. **[D]**
- Beam diventa conveniente se (a) il broker/hub è gestito da terzi che non devono leggere i contenuti, (b) si entra in una rete che già lo usa (EUCAIM, CCP, BBMRI-ERIC), (c) servono canali fra siti. **[D]**
- Nel cluster di test: provarlo come secondo trasporto, dietro la stessa interfaccia, e confrontare (dato utile per il paper).
- Catalogo, soglie k, policy, audit, pseudonimi: da costruire noi in ogni caso. Nessuna piattaforma trovata copre insieme L0, L1, C e catalogo sopra Girder/BIDS. **[D]**

## 1. Samply.Beam
Fonti: https://github.com/samply/beam (README), CHANGELOG https://raw.githubusercontent.com/samply/beam/main/CHANGELOG.md

**Architettura [V].** Broker centrale (uno per rete), Proxy per sito, CA = HashiCorp Vault parlata solo dal broker. ID gerarchici `app.proxy.broker`; solo il broker deve avere un FQDN. Le app locali parlano col Proxy in HTTP con `Authorization: ApiKey <AppId> <chiave>`. Il Proxy mantiene una connessione uscente al broker; un secondo proxy con lo stesso ID riceve 409 e si spegne.

**Sicurezza [V].** Corpo di task e risultati cifrato end-to-end (XChaCha20-Poly1305, chiavi incapsulate RSA-OAEP) e firmato; TLS sotto. Chiave privata generata al sito, CSR firmata a mano dall'operatore della CA (`beam-enroll` o openssl). Certificato scaduto/non valido → 424.

**Il broker vede [V]:** `from`, `to`, id, `status`, `ttl`, `failure_strategy`, `metadata` (in chiaro di proposito). **[D]** Vede anche orari, frequenza e dimensione dei messaggi: chi chiede a chi e quando.

**API [V].** `POST /v1/tasks`, `GET /v1/tasks?to=&filter=todo`, `GET /v1/tasks/<id>`, `PUT /v1/tasks/<id>/results/<app>`, `GET .../results`; long polling `wait_count`/`wait_time` (206 allo scadere); SSE sperimentale; stati `claimed|tempfailed|permfailed|succeeded`; `/v1/health` (con stato Vault) e `/v1/health/proxies`.

**Limiti.** Corpo ≤ 10 MB [V]. File grandi: socket cifrati (feature `sockets`, un solo destinatario) e Beam.File [V]; dettagli della cifratura dei socket non descritti nel README; Beam.File ha README dichiarato obsoleto e nessuna licenza rilevata dall'API GitHub [V]. Roadmap aperta: filtri sui metadata, OAuth2, metriche di uso [V]. **[D, letto `broker/src/task_manager.rs`]** i task stanno in memoria (mappe in-process, nessun database visto): un riavvio del broker perde quelli pendenti; chi invia deve saper ripubblicare. Da confermare con la prova di guasto. **[D]** Non c'è un'autorizzazione "chi può chiedere cosa a chi": l'app ricevente riceve un mittente verificato e decide.

**Deploy [V].** Immagini Docker (`samply/beam-broker`, `beam-proxy`); demo `./dev/beamdev demo`. Produzione: Vault "hardened" gestito a parte, nessun supporto dichiarato sul setup. Il README rimanda a `samply/beam-deployment`, che il 2026-12-25 risponde 404. Manifest Kubernetes/Helm ufficiali: non trovati (non cercati a fondo).

**Maturità [V].** Apache-2.0; 0.12.0 (2026-10-19), 0.12.1 nel CHANGELOG (2026-11-30); push il 2026-12-23; 29 stelle, sviluppo concentrato su 3 persone; ancora 0.x con breaking change fra minor. Con 0.12 backend crittografico aws-lc-rs. Audit citato: solo la libreria ChaCha20 (NCC, 2020), non Beam. Gruppo: Federated Information Systems, DKFZ (https://www.dkfz.de/en/federated-information-systems/software) [S].

**Chi lo usa.** Bridgehead per CCP/DKTK, BBMRI-ERIC, German Biobank Node (https://github.com/samply/bridgehead) [V]: solo connessioni uscenti HTTPS, anche dietro proxy. EUCAIM (immagini oncologiche) usa Lens + Beam nel pilota di ricerca federata [S: https://symposium23.eoscfuture.eu/wp-content/uploads/2023/09/4.-EOSC-Symp-2023-EUCAIM.pdf]. ECDC: nessuna evidenza trovata (una sola ricerca).

**App sopra Beam [V].** Beam.Connect (proxy HTTP dentro i task, allow-list delle destinazioni lato ricevente, niente streaming: https://github.com/samply/beam-connect). Focus (al sito: esegue query su Blaze/OMOP/SQL/Beacon e offusca i conteggi piccoli con rumore di Laplace e arrotondamento: https://github.com/samply/focus). Spot/Lens (lato hub: fan-out della query e UI: https://github.com/samply/spot) [C]. Lo schema Spot → Beam → Focus → store locale è quello che ci serve per L0.

### Integrazione con NeuroGirder [D]
```
Hub (Girder + plugin federazione) -> beam-proxy(hub) -> Broker (+Vault) <- beam-proxy(sito) <- connettore di sito -> Girder del sito
```
- Il **connettore di sito** (unico pezzo nostro nel trasporto): long poll `filter=todo`, valida la richiesta contro la politica locale, chiama route dedicate del Girder locale, risponde. Stesso schema di `hive_worker` in pull.
- Non usare Beam.Connect per esporre la REST di Girder: aprirebbe una superficie generica. Messaggi tipizzati e pochi (`catalog`, `count`, `rows`, `compute.submit`, `compute.status`).
- I worker di calcolo non cambiano: parlano solo col Girder del loro istituto.
- **Semplifica:** nessuna porta in ingresso al sito, identità di sito per certificato, cifratura verso il broker, retry/TTL.
- **Non fa:** catalogo, soglie, policy, approvazioni, audit, autenticazione degli utenti, revoca applicativa. La revoca del certificato passa da Vault (effetto sui proxy da provare).

## 2. Alternative

| Sistema | Risolve | Fiducia / rete | Licenza, stato | L0 / L1 / C |
|---|---|---|---|---|
| **vantage6** | analisi federata a container | HQ centrale; i nodi prendono i task; E2E per organizzazione opzionale, HQ legge i metadati [V]; allow-list di algoritmi e store al nodo [S] | Apache-2.0, 5.2.0 (2026-12-10) [V] | L0 con algoritmo, L1 no, **C sì** (il più vicino), catalogo no |
| **DataSHIELD/Opal** | statistica con controllo di disclosure, R | il client dell'analista chiama l'Opal di ogni sito: serve ingresso HTTPS al sito [C] | GPL-3.0, attivo [V] | L0 forte su tabelle; L1 no per principio; C solo funzioni R |
| **NVIDIA FLARE** | federated learning | server centrale, una porta; certificati/mTLS [S] | Apache-2.0, attivissimo [V] | solo training/analisi iterative |
| **Flower** | federated learning | i nodi si collegano in uscita al SuperLink [C] | Apache-2.0 [V] | idem |
| **COINSTAC** | neuroimaging decentralizzato (VBM, regressioni, ICA); "vault" con allow-list di calcoli [S] | app desktop + server centrale [C] | MIT; ultima release v6.9.8 mag 2025, ultimo push ago 2025 [V]: rallentato | C limitato; L0 no |
| **NeuroFLAME** | successore di fatto in area TReNDS/Calhoun [D], su NVFlare | solo uscita dai client, mTLS [V: preprint https://sciety.org/articles/activity/10.64898/2026.04.30.721881] | MIT, push 2026-12-17 [V]; preprint non revisionato | C (analisi di gruppo); L0/L1 no. **Da citare nel paper** |
| **Neurobagel** | ricerca di coorte federata su BIDS (catalogo + conteggi) | n-API per nodo, f-API centrale che le chiama: ingresso al sito [C]; `NB_RETURN_AGG`, `NB_MIN_CELL_SIZE` [V] | MIT, attivo [V] | **L0 e catalogo quasi pronti**, L1 parziale, C no |
| **PHT / PADME** | l'algoritmo (immagine Docker) viaggia fra le "station" | station che scarica e approva i train [C] | licenza non verificata | C; L0/L1 no. https://websites.fraunhofer.de/PersonalHealthTrain/ [S] |
| **GA4GH Beacon v2** | standard di scoperta: granularità `boolean`/`count`/`record` [V] | il client interroga il nodo (ingresso) [C] | specifica aperta | modello per L0/L1; nessun profilo imaging/BIDS trovato |
| GA4GH DRS/WES/TES, Passports | accesso a oggetti, esecuzione workflow, visti | API esposte dal sito [C] | specifiche | sovradimensionati per noi |
| XNAT federazione | condivisione fra istanze XNAT [C] | [C] | BSD [C] | non ci riguarda |
| EBRAINS MIP (Exareme) | statistica federata su variabili estratte, anche neuro [C] | [C] | [C] | L0; non verificato |
| TRE federati (DARE UK) | governance e architettura di riferimento, non software da installare [C] | | | riferimento per il paper |
| PySyft | calcolo remoto con approvazione [C] | | Apache-2.0 [V] | troppo invasivo, non consigliato |

Fonti: https://github.com/vantage6/vantage6 ; https://docs.vantage6.ai/en/main/node/configure.html ; https://raw.githubusercontent.com/vantage6/vantage6/main/docs/technical_reference/inter-component/encryption.rst ; https://github.com/obiba/opal ; https://pmc.ncbi.nlm.nih.gov/articles/PMC11968321 ; https://nvflare.readthedocs.io/en/main/user_guide/admin_guide/configurations/server_port_consolidation.html ; https://github.com/flwrlabs/flower ; https://pmc.ncbi.nlm.nih.gov/articles/PMC10315678/ ; https://github.com/NeuroFlame/NeuroFLAME ; https://github.com/neurobagel/recipes (template.env) ; https://raw.githubusercontent.com/ga4gh-beacon/beacon-v2/main/framework/json/common/beaconCommonComponents.json

## 3. Raccomandazione

**Strato trasporto.** Interfaccia minima al sito: `fetch_requests()`, `reply(id, risultato)`. Prima implementazione: HTTPS long-poll verso l'hub (TLS, un segreto per sito revocabile, come `workers/claim`). Seconda: Beam, nel cluster di test. L'autorizzazione non dipende mai dal trasporto. Costo di HTTPS puro: l'hub vede tutto, ma è anche il destinatario legittimo dei risultati, quindi l'E2E di Beam non aggiunge nulla finché broker e hub hanno lo stesso gestore. **[D]**

**Da costruire (plugin federazione + connettore):**
1. Catalogo sull'hub, alimentato dai siti (i siti spingono; l'hub non interroga).
2. L0: la soglia k si applica **al sito**, prima che il dato esca. Vocabolario di query chiuso (no filtri liberi) per limitare gli attacchi per differenza; soppressione complementare.
3. L1: id opachi = HMAC con segreto del sito; colonne da allow-list; date ed età a fasce.
4. Policy per sito (tool, variante, digest dell'immagine, N massimo sessioni, scadenza), valutata **al sito**; account di servizio di progetto locale; manifest approvato localmente.
5. Audit append-only **ai due capi** (richiesta, decisione, motivo, conteggi usciti), confrontabile.
6. Revoca: disabilita il sito sull'hub, l'account di servizio al sito, e il certificato in Vault se Beam.

**Riuso.** Forma delle risposte Beacon v2 (granularità) senza installare la reference implementation. Valutare Neurobagel come catalogo L0 *prima* di scriverne uno (spike di 1 giorno: MIT, BIDS, soglia minima già presente; ma vuole annotazione dei dati e n-API raggiungibili, quindi andrebbe portato sul nostro trasporto). COINSTAC/NeuroFLAME/vantage6/FLARE: solo se servirà analisi federata iterativa (L2), che oggi non è richiesta; il nostro C è "lancia un tool BIDS dove stanno i dati" e lo fa già BIDS Hive.

**Rischi.**
- Broker/hub centrale: punto unico di guasto; i siti devono continuare a lavorare da soli, le richieste scadono e si ripubblicano.
- PKI: Vault in produzione (unseal, backup, rinnovo, revoca) è un servizio in più che qualcuno deve possedere; firma delle CSR manuale.
- Beam 0.x, piccolo gruppo di manutentori; pin delle versioni.
- Hub compromesso: può chiedere tutto ciò che la policy concede. La policy al sito è il vero confine.
- L'account di servizio con READ sul grezzo è il bersaglio più sensibile; READ in Girder permette il download.
- Singoli siti piccoli: con soppressione al sito i totali di rete sono sottostimati; mandare all'hub i conteggi esatti violerebbe la regola k. **Decisione dell'utente/PI.**
- Differenze fra query successive: k da sola non basta; limitare e registrare le query.

**GDPR.** Le righe L1 restano dati personali per l'istituto che detiene la chiave. La CGUE (C-413/23 P, EDPS c. SRB, 4 set 2025) valuta la natura personale anche dal punto di vista dei mezzi del destinatario, ma non libera il mittente dai suoi obblighi [S: https://www.taylorwessing.com/en/insights-and-events/insights/2025/09/analysis-of-the-cjeu-judgment]. Linee guida EDPB 01/2025 sulla pseudonimizzazione in revisione [S]. Il broker vede i metadati di instradamento: `metadata` vuoto, nessun nome di progetto/dataset/soggetto negli ID Beam; chi gestisce broker/hub va nella DPIA (contitolare o responsabile: lo decide il DPO). EHDS (Reg. UE 2025/327): uso secondario dal marzo 2029, immagini dal marzo 2031 [S]; da citare nel paper, non blocca nulla.

## 4. Piano di prova sul cluster di test (dopo l'alfa)

**Prerequisiti:** #40 (lancio senza WRITE sul grezzo), route di progetto L0/L1, connettore, policy, audit.

**Topologia.** Un cluster, 4 namespace: `ng-hub` (Girder hub + Mongo), `ng-site-a`, `ng-site-b` (NeuroGirder completo + worker + beam-proxy + connettore), `ng-beam` (broker + Vault) più il beam-proxy dell'hub in `ng-hub`. NetworkPolicy default-deny: **nessuna rotta a↔b né ingresso hub→sito**; egress dei siti solo verso hub:443 (fase 1) o broker:443 (fase 2). Verificare che il CNI le applichi. Un secondo cluster serve solo se si vuole provare il NAT vero: non per la prima prova. Risorse: due stack completi su un nodo sono pesanti; calcolo pesante su un sito alla volta.

**Infrastruttura.** Immagini Beam e Vault copiate in Harbor, per digest. DNS: zona `neurogirder.internal` su dnsmasq con `hub.`, `site-a.`, `site-b.`, `broker.`; ingresso dall'esterno solo da `<IP_RICERCATORE>/32` come in `docs/deploy-test.md` §3 (broker e Vault **non** esposti). CA interna. Vault: per la prova va bene non hardened, ma su storage persistente (in dev mode un riavvio cancella i certificati) e dichiarato come tale.

**Dati.** OpenNeuro ds004199 (CC0, 170 soggetti: 85 FCD, 85 controlli). 100 soggetti come in `suite-test-alfa.md`, divisi 70/30 stratificati, seme fisso, liste versionate; lo sbilanciamento fa scattare la soglia sul sito piccolo.

**Fasi.** (1) trasporto HTTPS; (2) stesso set di scenari su Beam.

| Scenario | Criterio di riuscita |
|---|---|
| F1 L0, celle sopra e sotto k=5 | conteggi = quelli calcolati a mano dai participants.tsv; nessun valore <5 né ricavabile per differenza col totale |
| F2 query ripetute con filtri vicini | l'attacco per differenza fallisce o è rifiutato e registrato |
| F3 L1 | solo colonne ammesse; nessun `participant_id`, percorso, nome dataset nel payload e nei log (grep sugli originali) |
| F4 catalogo | aggiornamento visibile; dataset ritirato sparisce |
| F5 calcolo entro policy (MRIQC) | parte da solo, derivati solo al sito, all'hub solo lo stato |
| F6 calcolo fuori policy (tool, N, scadenza, digest) | rifiutato al sito con motivo; approvazione manuale funziona |
| F7 revoca di un sito / di una policy a job in corso | nuove richieste rifiutate entro un tempo dichiarato; job annullato, token non più valido |
| F8 guasto: broker/hub giù, sito offline, riavvio broker | siti autonomi; nessuna esecuzione doppia (idempotenza sull'id richiesta); richieste scadute o ripubblicate |
| F9 rete | da fuori nessuna porta dei siti raggiungibile; a↔b bloccato |
| F10 audit | ogni richiesta ha righe coerenti ai due capi; dall'audit si ricostruisce cosa è uscito |
| F11 sicurezza | segreto/certificato di A non impersona B; replay rifiutato; `metadata` del broker vuoto |

**Misure per il paper:** tempo di ingresso di un nuovo sito (passi manuali, minuti); porte in ingresso (0); componenti e RAM aggiunti per sito (HTTPS vs Beam); latenza richiesta→risposta L0/L1 e richiesta→job in coda (mediana, p95); byte usciti dal sito per scenario; tempo di propagazione della revoca; richieste perse/duplicate sotto guasto; equivalenza dei risultati federati con l'analisi sui 100 riuniti (conteggi esatti, IQM identici a parità di immagine); celle soppresse in funzione di k (3/5/10) e del numero di siti.

## 5. Agente dedicato (bozza, non creato)

**Nome/ruolo:** `federation-engineer`: progetta e implementa trasporto, connettore di sito, route di progetto, policy, audit; prova sul cluster insieme a `k8s-deployer`. Revisione sempre di `code-reviewer`; prova d'uso di `researcher-tester`. Modello Sonnet 5.6 (tocca permessi e dati clinici).

**Competenze:** permessi Girder 5 (gruppi, BOLA, token), REST/plugin, long polling e idempotenza, PKI/Vault e Beam, Kubernetes NetworkPolicy, disclosure control (k, soppressione complementare, differencing), BIDS.
**Skill:** girder-plugin-dev, clinical-data-rules, distributed-jobs, girder-security-testing, girder-client-access.
**Da leggere:** CLAUDE.md; ARCHITECTURE.md §7-13; docs/piano-alfa.md §6 bis e registro #40; docs/deploy-test.md; docs/suite-test-alfa.md; `bids_hive/.../{rest.py, pull_jobs.py, cohort.py, targets.py}`; questo rapporto; README e CHANGELOG di Beam.

**Vincoli non negoziabili:** il grezzo non esce mai dall'istituto; soglia e policy applicate al sito; il sito non si fida di gruppi o identità dichiarati da altri; solo connessioni uscenti dal sito; messaggi tipizzati con allow-list di campi; nessun identificativo in payload, `metadata`, ID, log; audit non modificabile; TLS sempre verificato; segreti e chiavi mai nel repo; solo dati pubblici/sintetici sul cluster di test; k predefinita 5.

**Non deve:** esporre la REST di Girder attraverso un tunnel generico; dare WRITE sul grezzo all'account di servizio; creare una coda parallela ai job Girder (né Celery per i tool); toccare oauth2 senza richiesta né trame-app; deployare su cluster condivisi, aprire porte, o iniziare la federazione prima dell'alfa senza l'ok dell'utente; usare dati veri prima di accordo e DPIA.

## Non verificato
Nulla è stato installato o provato. Non letti a fondo: documentazione vantage6 sulla rete dei nodi, Opal/DataSHIELD (soglie `nfilter`), FLARE/Flower su autorizzazione di sito, XNAT, EBRAINS, DARE UK, Passports/WES/TES, licenza PADME, testo della sentenza e del regolamento EHDS.
