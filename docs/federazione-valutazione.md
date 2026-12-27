# Federazione fra istituti: valutazione sul codice di oggi e sul cluster RKE2

Analisi del 2026-12-26. Nessun codice scritto, nulla installato o provato. L'implementazione parte solo dopo
l'alfa e con l'ok esplicito dell'utente. Parte da `federazione-ricerca.md` (2026-12-25) e dalle decisioni di
`piano-alfa.md` §6 bis, che qui non si ridiscutono.

Legenda: **[V]** verificato nel codice o nei file del repository; **[D]** dedotto; **[C]** da confermare.
Taglie: **S** una funzione o pochi file con test; **M** un modulo nuovo con i suoi test; **L** più moduli o più
componenti.

## 0. In breve

- Il prerequisito #40 risulta **già fatto** (commit `6d1941a`, test in `bids_hive/plugin_tests/test_launch_access.py`)
  [V]; il registro §7 del piano lo riporta ancora aperto.
- La prima prova può essere più piccola di quella della ricerca: L0 e catalogo come **pubblicazione fissa** del
  sito (nessuna query dall'hub), connettore che interroga l'hub a intervalli, niente long polling, niente Beam.
- Quattro punti non emersi prima e da decidere:
  1. se un ricercatore ottiene le righe L1, la soglia k di L0 non protegge più nulla (§6, decisione 5);
  2. un realm Keycloak di progetto usato per il login ai siti permette a chi lo gestisce di entrare in
     qualunque account locale con la stessa email, admin compreso (decisione 1);
  3. un Traefik condiviso lascia a `site-a` la strada per arrivare a `site-b` nonostante le NetworkPolicy (§4);
  4. il riassunto di `participants.tsv` di oggi non è riusabile com'è per L0 (§1).
- Spazio: tre istanze piccole stanno in circa 35-40 Gi dei circa 50 liberi, senza recon-all su larga scala.

## 1. Punto di partenza nel codice

### Cosa si riusa

| Pezzo | Dove | Uso nella federazione |
|---|---|---|
| Autenticazione del worker pull: segreto nell'header, confronto a tempo costante, revoca togliendo la voce | `pull_jobs.py:348-365`, `:188-207` [V] | stesso schema per il segreto di sito sull'hub (salvandone l'hash, non il valore) |
| Claim: il sito chiede, l'hub risponde subito, `{"job": null}` se non c'è nulla | `pull_jobs.py:210-264`, `:560-570` [V] | il connettore fa lo stesso; oggi **non** c'è long polling |
| Macchina a stati di `girder_jobs`, lease, reaper, tentativi massimi | `pull_jobs.py:153-185` [V] | le richieste sull'hub sono job con un handler proprio (nessuna coda parallela). Il codice del claim non si riusa così com'è: è legato a `diadema.workers` [D] |
| Token per job; download consentito solo se il proprietario del job ha ancora READ; revoca al termine | `pull_jobs.py:55-66`, `rest.py:1778-1812` [V] | i job federati girano a nome dell'account di servizio: togliergli READ ferma subito i download |
| Lancio con READ sulla sessione e WRITE sui derivati | `rest.py:898-931`, `:2085-2092` [V] | account di servizio senza WRITE sul grezzo |
| `diadema.launch_users` | `rest.py:499-505` [V] | se non è vuota, l'account di servizio va inserito |
| Manifest approvato e sua impronta | `manifest.py:50-53` [V] | la policy C si lega all'impronta del manifest |
| Scansione della coorte e lettura di `participants.tsv` con valori chiusi ed età troncata a 90 | `cohort.py` `_walk`, `_participants`, `_rows` [V] | base delle righe L1, dietro una allow-list nuova |
| Indice dataset: descrizione filtrata e aggregati dei partecipanti | `bids_import/dataset.py`, `description.py:40-72`, `participants.py` [V] | fonte del catalogo |
| Gruppi e ACL di Girder | core | `proj-<P>` creato a mano al sito; nessun plugin oggi crea o usa gruppi di progetto [V] |

### Cosa manca

- **Nessun plugin di federazione**: hub, segreti di sito, richieste, policy, approvazioni, audit, id opachi [V].
- **Audit**: non esiste un registro non modificabile [V].
- **La route coorte non si può esporre**: filtra per READ (`cohort.py:123-126`), restituisce `participant_id`,
  `path`, nome del dataset, `itemId`, `sessionFolderId` (`cohort.py:53-59`) [V]. `acq`, `task` e `run` sono
  etichette libere e non vanno in L1 [D].
- **Gli aggregati di bids_import non sono L0** [V]:
  - `K = 1` (`participants.py:35`), soppressione disattivata;
  - `count` esce anche sotto soglia (`participants.py:145-199`);
  - con due o più valori nascosti la cui somma è sotto K, `other` viene pubblicato lo stesso
    (`participants.py:88-97`): con K=5 due celle da 1 darebbero `other: 2`;
  - `missing` è esatto anche se piccolo (`participants.py:193-195`);
  - mediana e quartili e il nome libero del dataset (`description.py`) non vanno in un catalogo federato.
- **Lancio riusabile da codice**: la logica sta nei metodi REST (`runSessionTool` `rest.py:2151`, `runBatch`
  `rest.py:2591`) e usa `getCurrentUser()`; va estratta in una funzione [V].
- **Immagine del tool nella policy**: il server conosce l'impronta del manifest, non il digest dell'immagine
  che il worker esegue. Il controllo sul digest dell'immagine proposto nella ricerca **non è verificabile da
  Girder**: lo garantisce solo chi installa il worker al sito [D, dalle chiavi ammesse in `manifest.py:298-300`].

## 2. Architettura minima per la prima prova

Un solo plugin nuovo, `bids_federation`, con ruolo `hub` o `site` da impostazione.

```
ricercatore -> hub (Girder)  <---- HTTPS uscente ----  connettore del sito (nel Girder del sito)
                 catalogo, richieste, audit              policy, soglia k, id opachi, audit
                                                          |
                                                          job diadema_pull -> worker del sito
```

### Connettore di sito

Un thread nel processo Girder del sito, sul modello del dispatcher (`pull_jobs.py:416-462`): nessun componente
nuovo da distribuire, nessuna chiave API su disco, nessun token con READ sul grezzo fuori dal processo.
Stessa assunzione di oggi: un solo processo Girder. Interfaccia di trasporto, tre funzioni:

```
publish(release)         fetch_requests()         reply(request_id, result)
```

Interroga l'hub ogni pochi secondi. Il long polling si aggiunge solo se le latenze misurate lo chiedono.
Beam, se arriverà, è una seconda implementazione delle stesse tre funzioni. TLS sempre verificato
(`REQUESTS_CA_BUNDLE`).

### Quattro messaggi, con allow-list di campi

| Messaggio | Direzione | Contenuto |
|---|---|---|
| `release` | sito -> hub | catalogo e aggregati L0: etichetta pubblica scelta dal responsabile dei dati, colonne chiuse, celle già soppresse |
| `rows` (L1) | richiesta hub, risposta sito | id opachi, datatype, suffix, sesso, gruppo, fascia d'età, stato dei tool, metriche arrotondate |
| `compute.submit` (C) | richiesta hub, risposta sito | tool, parametri del manifest, id opachi o criteri chiusi |
| `compute.status` | sito -> hub | stato chiuso (in attesa di approvazione, rifiutata con codice, in corso, finita, errore); **mai** titolo o log del job, che contengono `sub-/ses-` |

Regole:
- **L0 senza query**: l'hub non sceglie filtri, riceve una tabella fissa di marginali (una variabile alla volta,
  niente incroci). Così l'attacco per differenza fra query non esiste; resta quello fra pubblicazioni
  successive: la pubblicazione è un atto del responsabile dei dati e si rifiuta se una cella cambia di un
  numero fra 1 e k-1 rispetto alla precedente.
- **L1**: `HMAC(segreto del sito, progetto || itemId)`; chiave da un Secret, mai nel repository; progetti diversi
  ottengono id diversi.
- **C**: policy del sito (tool, variante, impronta del manifest, parametri ammessi, N massimo, scadenza).
  Dentro la policy il job parte come account di servizio locale, con variante riservata al progetto (es.
  `fedP1`), mai `force` né `replace`: i risultati locali non si toccano. Fuori policy aspetta il responsabile.
  Una selezione con meno di k soggetti si rifiuta senza dire quanti erano, altrimenti C diventa un contatore.
- `derivatives/` va creata prima, con WRITE all'account di servizio: se manca, il controllo di oggi chiede
  WRITE sulla radice del dataset grezzo (`rest.py:898-905`) [V].
- **Audit ai due capi**: collezione senza route di modifica o cancellazione, ogni riga con l'hash della
  precedente. Sito e hub si scambiano l'hash di testa a ogni messaggio, così una riscrittura da un lato (anche
  da chi accede a Mongo) risulta dall'altro.
- **Idempotenza**: l'id della richiesta dell'hub è unico al sito; una seconda consegna restituisce la risposta
  già data e non crea job.

### Confini di fiducia

| Chi | Il sito si fida per | Non si fida per |
|---|---|---|
| Hub | dire che esiste una richiesta | permessi, gruppi, identità, soglie; la policy locale è il confine |
| Altro sito | nulla (non si parlano) | tutto |
| Worker del sito | come oggi (segreto e job token) | |
| Ricercatore remoto | nulla direttamente: non ha account né rotte sul sito | |

L'identità del richiedente la dichiara l'hub: un hub compromesso può mentire. Vedi decisione 2.
L'hub invece non si fida del contenuto che arriva da un sito: stessa validazione dei campi in ingresso.

### Cosa non si fa nella prima prova

Query ad hoc e incroci fra variabili; trasferimento di derivati verso l'hub o fra siti; analisi federata
iterativa (vantage6, FLARE, NeuroFLAME); Beam; Neurobagel; SSO fra istituti; più progetti contemporanei;
interfaccia web rifinita (bastano route e una pagina minima per approvare); dati veri.

## 3. Prerequisiti, in ordine

| # | Cosa | Taglia | Rischi |
|---|---|---|---|
| 0 | #40: **fatto** [V]. Restano: chiudere la voce nel registro; documentare `derivatives/` creata prima per l'account di servizio | S | basso |
| 1 | Chiudere nella revisione di sicurezza di `bids_hive` i punti #56 (a, b, d): titoli dei job dopo revoca, ACL delle sottocartelle in upload | S | permessi |
| 2 | Scheletro `bids_federation`: ruolo, segreto di sito, richieste come job con handler proprio, audit concatenato | M | BOLA sulle richieste di altri siti o progetti: test di rifiuto per ogni rotta |
| 3 | L0 e catalogo: soppressione con k di progetto (predefinito 5), complementare anche per `other`, `missing` e totale; etichetta pubblica; regola fra pubblicazioni | M | è il punto più delicato per la privacy; test con celle costruite a mano |
| 4 | Connettore: publish, fetch, reply, scadenza delle richieste, idempotenza, hub irraggiungibile | M | doppia esecuzione, richieste perse |
| 5 | Estrarre il lancio di sessione da `rest.py` in una funzione usabile con un utente esplicito | M | file ad alto rischio: solo spostamento, con la suite di oggi verde |
| 6 | Policy e calcolo C: valutazione, approvazione, job con variante riservata, annullo alla revoca | L | un errore esegue calcolo non autorizzato |
| 7 | L1: allow-list, HMAC, fasce, arrotondamenti, permesso separato | M | re-identificazione; ds004199 è pubblico, quindi le metriche esatte si ricollegano banalmente |
| 8 | Overlay per tre istanze (§4) | M | nomi `neurogirder.internal` e namespace fissi in più manifest [V]; quota |

2-4 bastano per la prima demo (L0 fra due siti); 5-6 aggiungono C; 7 è indipendente.

## 4. Topologia sul cluster RKE2

Tre namespace, `ng-hub`, `ng-site-a`, `ng-site-b`, ciascuno con un overlay proprio (git-ignorato) derivato da
`deploy/k8s/base`. L'istanza `neurogirder` esistente resta com'è: serve alle prove dell'alfa.

Ogni istanza ha Girder, MongoDB, Redis, RabbitMQ e `celery-worker` (Girder 5 richiede la coda `local` anche
sull'hub) [D]. I siti aggiungono il validator, se serve, e MRIQC con KEDA.

### Storage (Cinder)

La classe usata finora trattiene i volumi (`Retain`): a fine prova i PV vanno cancellati a mano o la quota resta
occupata [D dal registro H4].

| Volume (Gi) | hub | site-a (70 soggetti) | site-b (30) |
|---|---|---|---|
| assetstore | 1 | 10 | 5 |
| mongo | 2 | 5 | 5 |
| rabbitmq | 1 | 1 | 1 |
| postgres di Keycloak | 0 | 2 | 2 |
| **totale** | **4** | **18** | **13** |

Totale **35 Gi** su circa 50 liberi. Con 10 Gi anche per site-b, 40. Con assetstore da 20 Gi per sito non ci
sta (60). ds004199, 100 soggetti, è circa 2,4 GB (circa 1,7 + 0,7) e i derivati MRIQC pochi GB
(`suite-test-alfa.md`): basta. recon-all sui 100 non basta.

- **Attenzione**: Girder rifiuta gli upload sotto 10 GB liberi (predefinito). Con assetstore così piccoli serve
  `GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES` (es. 1024), documentato in `deploy/full/README.md` [V].
- La cache di build da 60 Gi è ancora allocata (registro H7) [V]: liberarla raddoppia il margine. Decide l'utente.

### CPU e memoria

Richieste a riposo: circa 1,5 GiB per istanza, circa 2 con Keycloak; limiti circa 8-10 GiB [D dai manifest].
MRIQC chiede 2 CPU e 16 GiB per job (`mriqc-keda/scaledjob.yaml`) [V]: un job alla volta per sito. La capacità
libera dei 5 worker non è stata controllata [C].

### Cosa si condivide e cosa no

| Si condivide | Non si condivide |
|---|---|
| Harbor (stesse immagini, pull secret per namespace) | MongoDB, Redis, RabbitMQ, assetstore |
| Operatore KEDA (ScaledJob e TriggerAuthentication per namespace) | Secret, segreti di worker e di sito, chiave HMAC, account admin |
| Traefik, con un Ingress e un certificato per istanza (il `TLSStore default` è uno solo nel cluster: resta all'istanza attuale) [V] | gruppi, policy, audit |
| CA interna di prova (copiare `ca.crt`/`ca.key` nei tre overlay prima di `gen-secrets.sh`) [D]. In un deploy vero ogni istituto ha la sua | Keycloak, o almeno il realm (decisione 1) |

Lavoro sugli overlay: nomi (`girder.a.neurogirder.internal` sta dentro il vincolo di nome della CA [V]),
`KC_HOSTNAME`, `GIRDER_API_URL` in più manifest, `hostAliases`, nome del Middleware
(`neurogirder-allowlist@kubernetescrd` contiene il namespace) [V].

### NetworkPolicy

La base è già default-deny in ingresso e uscita [V]; va ripetuta nei tre namespace. In più:
- siti: egress di Girder verso l'endpoint dell'hub;
- hub: nessun egress verso i siti (si toglie al pod Girder dell'hub l'eccezione verso Traefik);
- che il CNI del cluster applichi le policy va verificato [C].

**Limite del Traefik condiviso** [D]: i pod di un sito devono raggiungere Traefik (worker e login passano
dall'Ingress), e Traefik serve anche gli host dell'altro sito. Le NetworkPolicy non distinguono l'host HTTP:
`a -> b` via Ingress resta possibile a livello di rete e lo ferma solo l'autenticazione. Due strade: accettarlo
e dichiararlo in F9 (raccomandata per la prima prova), oppure un piccolo proxy TLS in ogni namespace e nessuna
uscita dei siti verso Traefik. Per hub e sito conviene comunque un endpoint dedicato all'hub, così la regola di
uscita del connettore punta solo a quello.

## 5. Scenari F1-F11

Dati: 100 soggetti di ds004199 (50 + 50), divisi 70/30 stratificati con seme fisso, liste versionate. Colonne di
`participants.tsv` da confermare sul file [C]. k = 5. Ogni scenario ha prima un test pytest-girder su dati
sintetici; sul cluster gira uno script che scrive un TSV dei risultati.

| # | Prova concreta | Riuscita | Misura e come |
|---|---|---|---|
| F1 | Pubblicano i due siti; marginali sesso, gruppo, fascia d'età | uguali al calcolo di uno script indipendente sui TSV; nessuna cella 1-4, né ricavabile dal totale | celle soppresse per k = 3, 5, 10 (script offline) |
| F2 | Parametri di filtro aggiunti alle route; poi site-b aggiunge 1 soggetto e ripubblica; poi ne aggiunge 5 | parametri 400; prima pubblicazione rifiutata, seconda accettata; tutto in audit | numero di rifiuti registrati |
| F3 | Richiesta L1 su entrambi | solo colonne ammesse; `grep` di tutti i `participant_id`, nomi file, cartelle e dataset su payload, audit e log: zero | byte della risposta (dall'audit) |
| F4 | Pubblica, poi ritira un dataset al sito | compare e sparisce dal catalogo | secondi fra ritiro e sparizione |
| F5 | MRIQC su 3 sessioni di site-a entro policy | parte da solo; derivati solo in `derivatives/mriqc-fed...` al sito; all'hub solo lo stato; risultati locali invariati | richiesta -> job in coda, mediana e p95 su 30 richieste (timestamp dei due audit, stesso NTP) |
| F6 | Tool non ammesso, N oltre il massimo, policy scaduta, manifest riapprovato, selezione sotto k; poi approvazione manuale | rifiuto al sito con codice; dopo approvazione parte | tabella caso -> esito |
| F7 | Revoca della policy e del segreto di sito con un job in corso; poi togliere READ all'account di servizio | nuove richieste rifiutate; job annullato; il job token non scarica né scrive | secondi dalla revoca al primo 401/403, per ciascuna delle tre revoche |
| F8 | Hub a zero repliche 10 minuti; connettore di site-b fermo; riavvio del Girder di un sito a richiesta presa in carico | i siti lavorano; una sola esecuzione per id; scadute o riconsegnate | richieste perse e duplicate su N inviate |
| F9 | `kubectl get svc,ingress`; scansione da fuori (la fa l'utente); prove `curl` da pod `a -> b` (Service e Ingress) e `hub -> sito` | nessuna porta di sito aperta per la federazione; Service bloccati; via Ingress solo 401 (limite del §4) | porte in ingresso richieste dalla federazione: 0 |
| F10 | Confronto automatico dei due audit dopo F1-F8 | ogni richiesta ha righe coerenti; catena di hash integra; una riga alterata a mano in Mongo viene rilevata | righe discordanti |
| F11 | Segreto di A usato per B; risposta per la richiesta di un altro sito; replay; utente senza `proj-<P>` sull'hub; TLS con CA sbagliata | tutti rifiutati e registrati | tabella caso -> codice HTTP |

Misure generali per il paper:
- **Tempo di ingresso di un sito**: si ripete l'ingresso di site-b da namespace vuoto, seguendo solo la guida;
  cronometro dal primo comando alla prima pubblicazione accettata, contando i passi manuali; separare il tempo
  di pull delle immagini (minuti per Girder da sola, registro H7).
- **Byte usciti dal sito**: somma delle dimensioni dei corpi registrata dal connettore per messaggio; non
  include l'overhead TLS, va detto.
- **Componenti e RAM aggiunti per sito**: `kubectl top` prima e dopo (con il connettore in-process i componenti
  aggiunti sono 0).
- **Equivalenza**: conteggi federati contro quelli sui 100 riuniti; IQM MRIQC sulle stesse 3 sessioni lanciate
  localmente e via federazione, a parità di immagine.

## 6. Decisioni aperte (utente / PI)

1. **Keycloak per istituto o realm broker.**
   - *Per istituto*: ogni sito configura il proprio realm; il progetto non ha alcun potere di login sul sito.
     Costa un Keycloak (o realm) per istituto e l'onboarding dei membri sull'hub.
   - *Broker di progetto*: un solo login per i ricercatori, ma se i siti lo usano come provider, `oauth2` collega
     l'account locale **per email** (`oauth2/girder_oauth/providers/base.py:143-145`, con email verificata
     asserita dal provider) [V]: chi gestisce il broker può entrare come qualunque utente del sito. Inoltre
     l'istanza ha un solo realm configurabile [V].
   - *Raccomandazione*: Keycloak per istituto; il login dei siti non passa mai da un IdP del progetto. Un broker
     si può usare solo per l'hub. Nella prova: un solo Keycloak con due realm se serve risparmiare spazio,
     dichiarandolo. Nessuna modifica a `oauth2`.
2. **Come il sito decide su chi chiede.** La richiesta arriva dall'hub, quindi l'identità è dichiarata dall'hub,
   e il vincolo è che il sito non se ne fidi. Raccomandazione: il sito autorizza il **progetto** (policy e
   gruppo `proj-<P>` locale con account di servizio e responsabili) e tiene una lista locale degli id dei
   richiedenti ammessi, per audit e revoca; accettare per iscritto che l'hub è fidato per l'autenticazione dei
   membri e per nient'altro. La firma del richiedente verificata al sito si valuta solo se il DPO la chiede.
3. **Catalogo: Neurobagel o nostro.** Raccomandazione: nostro, cioè la tabella fissa del `release` dagli indici
   esistenti. Neurobagel vuole annotare i dati e n-API raggiungibili (ingresso al sito) [C, dalla ricerca]; uno
   spike di un giorno dopo la prima prova, per il confronto nel paper.
4. **Conteggi esatti all'hub o soppressione al sito.** Raccomandazione: soppressione al sito (già deciso per k);
   i totali di rete si mostrano come "almeno N" con il numero di siti che hanno soppresso. Niente conteggi
   esatti all'hub.
5. **Chi può avere L1.** Con le righe per immagine chiunque ricostruisce le celle soppresse in L0. Raccomandazione:
   L1 è un permesso separato nella policy di ogni sito, concesso solo dopo l'accordo; L1 spento per default;
   nessuna riga se il rilascio copre meno di k soggetti; scrivere nella DPIA che k protegge solo chi ha L0.
6. **Beam nella prima prova.** Raccomandazione: **no**. Prima HTTPS completo su F1-F11; poi Beam come secondo
   trasporto sugli stessi scenari se serve il confronto per il paper (broker, Vault con 1-2 Gi e un proxy per
   istanza in più).
7. **Connettore in Girder o processo separato.** Raccomandazione: thread in Girder. Separato se l'istituto vuole
   dare l'uscita di rete a un pod distinto da quello che legge il grezzo.
8. **Etichetta pubblica dei dataset.** Il vincolo vieta i nomi dei dataset nei messaggi, ma un catalogo sfogliabile
   ha bisogno di un nome. Raccomandazione: campo scritto apposta dal responsabile dei dati, mai il nome della
   cartella o di `dataset_description.json`.
9. **`a -> b` via Ingress condiviso**: accettare per la prima prova (raccomandato) o proxy TLS per namespace (§4).
10. **Spazio**: liberare la cache di build da 60 Gi prima della prova? Raccomandazione: sì, se le build sono
    ferme; si ricostruisce.

## 7. Tappe dopo l'alfa

| Tappa | Contenuto | Criterio di uscita |
|---|---|---|
| T0 | Ok dell'utente; decisioni 1, 2, 4, 5 prese | scritte in `piano-alfa.md` §6 bis |
| T1 | Due istanze in docker compose (hub e un sito, poi due): scheletro, audit, `release` L0, connettore | pytest con rifiuti (segreto, progetto, soglia, differenza fra pubblicazioni); F1, F2, F4, F10 in locale |
| T2 | Lancio estratto in funzione; policy e C | F5, F6, F7 in locale; suite `bids_hive` verde; revisione di `code-reviewer` e prova del `researcher-tester` |
| T3 | L1, se la decisione 5 lo consente | F3, F11 |
| T4 | Tre namespace sul cluster RKE2 | F1-F11 con le misure in un registro versionato; guida aggiornata |
| T5 | Facoltativa: Beam dietro la stessa interfaccia | stessi scenari, tabella di confronto |
| T6 | Dati veri | solo dopo accordo fra istituti, DPIA e revisione di sicurezza del plugin |
