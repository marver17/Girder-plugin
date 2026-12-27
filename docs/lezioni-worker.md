# Portare un tool su un worker a manifest: lezioni apprese

Registro delle lezioni raccolte portando MRIQC, bids-validator, FreeSurfer e LST-AI sul worker push/pull
descritto dal manifest (F1.h, F1.i). Serve a scrivere la skill e l'agente per costruire nuovi worker: ogni porting
aggiunge qui cosa è servito, cosa è stato difficile e cosa ha richiesto codice fuori dal manifest.
LST-AI è il caso di prova "voglio aggiungere un worker al mio set": se ne misura la facilità.

## Lezioni

| # | Lezione | Da dove | Regola per la skill |
|---|---|---|---|
| 1 | I flag scritti dalla documentazione erano sbagliati: tre opzioni di recon-all non esistono in 8.1.0; il task Celery di LST-AI chiamava una CLI e un `report.json` inesistenti | FreeSurfer, LST-AI | Prima del manifest: `--help` (e, se serve, il sorgente) **dentro l'immagine** con la versione fissata |
| 2 | Il tool manda telemetria in rete (MRIQC → migas) | MRIQC | Cercare telemetria e download a runtime; disattivarli con flag fissi (`--notrack`); prova con `--network none` |
| 3 | Senza seme casuale i risultati non sono confrontabili con il locale | MRIQC | Esporre il seme (`random_seed`) e confrontare con un run locale identico |
| 4 | Le variabili d'ambiente del worker (secret) finivano nei file di output (`recon-all.env`) | FreeSurfer | `clean_env` per il processo del tool; escludere dall'upload i file che copiano l'ambiente |
| 5 | La scelta automatica degli input va scritta come regola (T1w non `ce-`, T2w se presente, FLAIR mai automatico, T2+FLAIR insieme rifiutati) | FreeSurfer, LST-AI | `inputs.mode: roles` con `min`/`max`/`auto`; i ruoli obbligatori controllati anche nel worker |
| 6 | Un rilancio lascia file dei run precedenti | FreeSurfer, LST-AI | Marcare i risultati (albero o singoli file) e potarli; non esporre opzioni di cui non si conoscono gli output (`segment_only` e' entrato solo dopo averli letti nel sorgente) |
| 7 | Lo schema dei risultati non copriva tutti i casi (file singoli con nomi BIDS) | LST-AI | Ogni nuovo tipo di risultato va nello schema (`results.files`), non in codice ad hoc |
| 8 | Nomi non BIDS nei derivati (`*_stats.tsv`) | LST-AI | `.bidsignore` e `GeneratedBy` in `dataset_description.json`; verificare il layout BIDS-Derivatives |
| 9 | Licenze e modelli | FreeSurfer, LST-AI | Licenza montata a runtime, mai nell'immagine; modelli dentro l'immagine, leggibili dall'utente non root |
| 10 | Sicurezza del contenitore | MRIQC pull | Utente non root, filesystem in sola lettura, `emptyDir`/volumi solo per cache e temporanei, digest della base fissato dopo il primo pull |
| 11 | Girder e immagini dei worker vanno aggiornati insieme (il token dati è stato tolto: worker vecchi rifiutano i job) | F1.i | Annotare nel CHANGELOG ogni cambio del contratto worker ↔ Girder |
| 12 | Un manifest cambiato va riapprovato (approvazione per digest) | MRIQC, FreeSurfer | Dopo ogni modifica al manifest: Workers → Test → Approve |
| 13 | In un pod il tool vede CPU e memoria del **nodo**, non i limiti del pod: MRIQC su minikube (limite 4 CPU, 10 GiB) ha scelto `nprocs = 16` e ha visto 30 GB | MRIQC su Kubernetes | Il worker legge i limiti del contenitore (cgroup) e li usa come default e tetto dei parametri di parallelismo e memoria |
| 14 | L'immagine del worker era più vecchia del codice (partiva in push, senza pull) | Prova KEDA | Ricostruire le immagini a ogni cambio del worker; controllare la versione dichiarata al primo contatto |
| 15 | KEDA può creare pod in più nella finestra "pod partito, claim non ancora fatto" (la coda scende solo al claim) | Prova KEDA | Sonda di prontezza dopo il claim + `pendingPodConditions: ["Ready"]`; `WORKER_MAX_IDLE` breve |
| 16 | recon-all (tcsh) usciva subito con "/root: Permission denied.": il sottoprocesso ereditava `PWD=/root` (WORKDIR della base FreeSurfer, illeggibile all'utente non root) | FreeSurfer push | `clean_env` toglie `PWD`/`OLDPWD`; nel Dockerfile `WORKDIR` nella home dell'utente del worker. Provare il tool nell'immagine come utente non root prima del primo job |
| 17 | Girder rifiuta ogni upload ("Assetstore is unavailable or has insufficient free space") sotto i 10 GB liberi (riserva di `GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES`): il job finisce in errore e anche il log del tool si perde | FreeSurfer sul dev (immagine da 26 GB) | Controllare lo spazio libero del disco dell'assetstore prima delle prove con immagini grandi; il messaggio arriva al worker solo come HttpError 400 |
| 18 | Con FreeSurfer 8.1.0 `mris_volmask` (ribbon) dichiara invalida la licenza e va in segmentation fault, mentre gli altri binari e lo stesso `mris_volmask` senza `--parallel` la accettano. Ipotesi: race fra i due thread di `--parallel` (messaggio stampato due volte; recon-all cita il fix upstream ad53c019). Aggirato con un wrapper in `PATH` che toglie `--parallel`: recon-all `-all` completo riuscito il 2026-12-24 | FreeSurfer push sul dev | Prima di dare la colpa all'input, cercare il passo nel sorgente del tool e riprodurlo isolato (stesso binario, stessi argomenti) |
| 19 | Un file vuoto (`stats/synthseg.tiv.dat` di recon-all) fermava l'upload: requests, con un file aperto di lunghezza 0, aggiunge `Transfer-Encoding: chunked` accanto a `Content-Length: 0` e uvicorn rifiuta la richiesta | FreeSurfer `-autorecon1` | Nei test del worker caricare anche un file vuoto; mai passare un file aperto vuoto a requests |
| 20 | `recon-all -version` non controlla la licenza; `mris_volmask` (senza `--parallel`) su un soggetto inesistente sì ("Invalid FreeSurfer license key" con una licenza finta) in pochi millisecondi | Controllo all'avvio | Ogni tool con licenza: trovare il comando più economico che la verifica davvero, provandolo con una licenza finta e con quella vera; il worker non offre il tool se fallisce |
| 21 | I flag di un manifest valgono per la versione su cui sono stati verificati | `min_version` | Dichiarare `min_version` (stringa fra apici) con `version_command`; il worker non offre il tool sotto quella versione o se non la riconosce |
| 22 | Una variabile letta dal worker ma non elencata nell'`environment` del compose non ha effetto, anche se esportata (`WORKER_MAX_JOBS`, `WORKER_MAX_IDLE`) | Guida ai worker remoti | A ogni nuova variabile del worker aggiornare i compose che la usano; verificare con `docker compose config` |
| 23 | Un secret scritto sulla riga di comando resta nella history della shell | README dei worker remoti | Nei comandi documentati i secret stanno in `.env` (600), mai inline |
| 24 | In Kubernetes i Service iniettano variabili `<NOME>_PORT=tcp://…` nei pod: il Service `girder` rompeva Girder (`GIRDER_PORT`) | Manifest di `deploy/k8s` | `enableServiceLinks: false` in ogni pod; un worker nuovo entra con le etichette `role: push-worker`, altrimenti la NetworkPolicy lo isola |
| 25 | Il worker e' PID 1 e i nipoti del tool restano zombie dopo un annullamento. `tini` li raccoglierebbe, ma terrebbe nel suo ambiente il secret (stesso uid del tool, leggibile da `/proc/1/environ`: `protect_process` copre solo il worker) | #84 | Niente init nelle immagini dei tool: li raccoglie il worker (`reap_orphans`, solo senza un tool in esecuzione) |

## Facilità: cosa ha richiesto codice fuori dal manifest

Da ridurre: ogni voce è un punto in cui "aggiungere un worker" non è solo scrivere un manifest e un Dockerfile.

| Tool | Fuori dal manifest | Note |
|---|---|---|
| FreeSurfer | Lista fissa dei tool in `rest.py` (`tool_id == "freesurfer"`), mappatura dei vecchi parametri, parser delle statistiche nel worker | La lista fissa è una ridondanza da togliere |
| LST-AI | Stessa lista fissa in `_tool_config`, `threshold` ammesso solo per `lstai` in `manifest.py`, parser dei risultati `lstai_results.py` (con controllo delle unità), percorso BIDS degli input, `*_stats.tsv` in `.bidsignore` e potatura in `rest.py`, widget in `ResultsWidget.js`, FLAIR obbligatoria in `DiademaPanel.js` | La lista fissa e `threshold` andrebbero derivati dal manifest; potatura e percorso degli input valgono per ogni `results.files` |

## Suite di comandi: solo manifest (2026-12-27)

Prova con due comandi finti (`hive-worker/tests/fixtures/suite/`, il tool e' `sh`): dal YAML al derivato servono
due file di circa 25 righe, `WORKER_MANIFEST_DIR` e, nella pagina admin, Test, Assign, Save, Approve. Nessuna riga
di codice per tool. Per arrivarci e' servito codice generico (nomi dalle entita' dell'input, `suite`, `cli`,
tool offerti al Test, thread dal cgroup). La prova ha trovato un presupposto nascosto: `results.files` leggeva
`manifest["params"]` e falliva con `KeyError` per un tool senza parametri (tutti i tool veri ne hanno).
Non provato: un'immagine vera di una suite, ne' il run completo con Girder e worker in esecuzione insieme.

## Da misurare nel porting di LST-AI

- Tempo e passi dal pull dell'immagine al primo job riuscito.
- Quante correzioni al manifest dopo `lst --help` e dopo il primo run vero. Dopo `lst --help` e il sorgente
  (2026-12-25): flag, nomi degli output e colonne dei CSV erano giusti; aggiunti quattro parametri; le mappe di
  probabilita' stanno in `--temp` con il prefisso fisso `sub-X_ses-Y` (spostato `--temp` nella cartella del soggetto).
  Un flag a due valori (`--clipping`) si esprime con due parametri come segnaposto nel `command`.
- Primo run vero (2026-12-25, dati sintetici, CPU): fallito in 20 s perche' i modelli HD-BET della base sono 0600 di
  root e il worker non e' root (`chmod a+r` nel Dockerfile); poi riuscito in 100-140 s, mappe di probabilita' e
  `segment_only` compresi. Zero modifiche al codice di Girder; nel worker solo il log degli output facoltativi mancanti.
- Quante modifiche al codice di Girder o del worker (obiettivo: zero).

## MRIQC sul cluster: `--mem-gb` non accetta decimali (2026-12-25)

Col manifest `mriqc` v6 approvato e senza `mem_gb` dal lancio, il runner passa `--mem-gb` = 90% del limite di memoria
del contenitore con un decimale (pod da 7 GiB: `6.3`). MRIQC 26.1.1 lo rifiuta subito (`cli/parser.py`, `_to_gb`:
tiene solo le cifre e legge il resto come unita', `KeyError: '3'`, exit 1). Vale per ogni limite il cui 90% non e'
intero, quindi non solo su Kubernetes. Aggiramento usato: lanciare con `mem_gb` intero (6), che il runner scrive
`6`. Corretto il 2026-12-25 in `runner._within_limits`: per `limit: memory_gb` il valore automatico e' in GB interi per
difetto (nessuna riapprovazione del manifest; va ricostruita l'immagine). Un `mem_gb` frazionario scelto dall'utente
fallisce ancora in MRIQC.

## MRIQC sul cluster: memoria di una T1w (2026-12-25)

`synthstrip` (skull stripping di MRIQC 26) occupa da solo oltre 7 GB su una T1w di ds004199 (`acq-iso08`): pod
ucciso (OOMKilled) con limite 7Gi e 8Gi, riuscito con 11Gi e `nprocs=1` (picco del cgroup 9,7 GiB, anon 8,4 GiB).
`mem_gb` non lo limita. `resources.memory_gb: 8` del manifest e' quindi basso per questo caso. Dopo l'OOM il lease
scade e il job torna in coda da solo (circa 4 minuti), ma rifarebbe lo stesso OOM fino a 3 tentativi.

Prova del passo 7 (stesso giorno, pod 11Gi, `nprocs=1`, `mem_gb=6`): su due soggetti con volumi identici
(208x320x320, 0,8 mm) `sub-00002` è riuscito (anon massimo campionato 8,5 GiB), `sub-00003` è stato ucciso due volte in
`synthstrip` (anon-rss 10,8 GiB). 11Gi non ha margine: per un batch serve un limite più alto.

## OOM: il kernel puo' uccidere anche il worker (alfa-2, 2026-12-26)

Con cgroup v2 Kubernetes imposta `memory.oom.group=1`: l'OOM di un tool uccide tutto il contenitore, PID 1
compreso. In Compose muore solo il processo piu' grosso. Il worker copre i due casi: contatore `oom_kill` di
`memory.events` attorno al tool, e marcatore `job.json` nella cartella del job, letto al riavvio del contenitore
(serve `restartPolicy: OnFailure`; la cartella deve sopravvivere al riavvio, come un `emptyDir` o il volume `/tmp`).
Il codice d'uscita non basta: in recon-all muore `mri_synthseg`, un nipote, e lo script esce con un codice suo.
`resources.memory_gb` di un manifest e' il picco: un worker con meno memoria non riceve il job.

