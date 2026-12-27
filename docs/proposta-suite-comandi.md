# Suite di comandi (ANTs, FSL, AFNI) in BIDS Hive: proposta

Valutazione di progetto del 2026-12-27 (girder-architect, sola lettura), da discutere prima di scrivere codice.
Richiesta dell'utente: un worker nuovo può essere una suite con molti comandi; tutti i comandi devono poter essere
lanciati ed essere ben visibili a schermo.

## In breve

- **Modello:** un manifest per comando, raggruppato da un campo `suite`. Approvazione, impronta, job type, coda,
  varianti e derivati restano quelli di oggi.
- **Primo passo forse senza codice server:** `N4BiasFieldCorrection` sembra esprimibile con lo schema attuale
  (`roles` + `results.files`). Dedotto dal codice, da provare con un run vero.
- **Lavoro vero:** input presi dai derivati, nomi e datatype degli output, un'interfaccia che regga decine di comandi.
- **Limite:** "tutti i comandi" non vuol dire riga di comando libera. Restano fuori GUI interattive, pipe, espressioni
  a testo libero (`3dcalc -expr`) e le sintassi composte di `antsRegistration` (`MI[fixed,moving,1,32]`). Si arriva a
  un catalogo ampio di comandi e preset approvati.

## Ostacoli oggi, per impatto

| # | Ostacolo | Dove |
|---|---|---|
| 1 | L'interfaccia elenca tutti i tool (select del batch, una riga per tool nella sessione, una colonna per tool nella matrice) | `web/src/components/BatchLaunch.vue`, `SessionPanel.vue`, `bids_hive/.../matrix.py`, `cohort.py` |
| 2 | Input solo NIfTI grezzi della sessione: niente derivati, trasformazioni, bvec/bval, template | `rest.py` (`_session_candidates`), `manifest.py` |
| 3 | Output solo `.nii.gz`/`.tsv`, sempre in `anat/`; il nome perde `acq-`/`run-` | `manifest.py`, `hive_worker/runner.py` (`_upload_files`) |
| 4 | Selettori di file dell'app cablati per freesurfer e lstai | `web/src/launch.js` |
| 5 | `cli` solo minuscole senza punto: `N4BiasFieldCorrection`, `antsBrainExtraction.sh` rifiutati | `manifest.py`, `runner.py` |
| 6 | Approvazione un tool alla volta; l'admin non vede i flag appesi dal worker | `pull_jobs.py`, `WorkerRow.vue` |
| 7 | Tool del worker scritti a mano, separati da virgola | `settings.py`, `WorkerRow.vue` |
| 8 | Il worker pull manda tutti i manifest a ogni claim (tetto 1 MB) | `pull_jobs.py`, `hive_worker/__init__.py` |
| 9 | Un parametro è un argomento a sé: sintassi composte non esprimibili | `manifest.py` |

## Modello dei dati

| Opzione | Giudizio |
|---|---|
| Un manifest di suite con N comandi | No: cambiare un flag farebbe decadere l'approvazione di tutta la suite |
| **Un manifest per comando + `suite`** | **Sì:** `tool: ants-n4`, job type `bids_hive.ants-n4`, `derivatives/ants-n4[-variante]` |
| Generazione da `--help` | Solo bozza offline per lo sviluppatore, mai a runtime (lezioni 1 e 6) |

- `tool` minuscolo, max 32 caratteri; il nome vero del comando in `cli`. Nessun tool `ants` da solo (la variante
  `n4` scriverebbe in `derivatives/ants-n4`).
- Niente `derivatives/ants/` unica: `diademaVariant` è per tool e i comandi si scontrerebbero.
- Manifest in `ants-worker/manifests/`, letti con `WORKER_MANIFEST_DIR` (non in `hive_worker/manifests/`, che tutte le
  immagini caricano).

Pilota con lo schema di oggi (flag ANTs da verificare con `--help` nell'immagine):

```yaml
tool: ants-n4
version: 1
runner: generic
name: ANTs
title: ANTs N4BiasFieldCorrection
description: Bias field correction of a T1w image
inputs:
  mode: roles
  layout: bids
  roles:
    t1w: {modalities: [T1w], min: 1, max: 1, flag: "-i"}
params:
  shrink_factor: {type: integer, min: 1, max: 8, default: 4, flag: "-s", label: Shrink factor}
  timeout: {type: integer, default: 3600, min: 60, max: 21600, label: Timeout (seconds)}
command: ["N4BiasFieldCorrection", "-d", "3", "-o", "{work_dir}/{subject}/n4.nii.gz"]
version_command: ["N4BiasFieldCorrection", "--version"]
resources: {cpu: 2, memory_gb: 4, gpu: false}
results:
  files:
    outputs:
      - {path: n4.nii.gz, name: desc-n4_T1w.nii.gz, required: true, description: "Bias corrected T1w."}
```

Aggiunte allo schema (dal passo 2): `suite: {id, title, group}` (solo catalogo e client), `cli` con maiuscole e punto,
`advanced: true` sui parametri.

**Boutiques:** non come formato nativo (niente ruoli BIDS, widget, QC; ammette testo libero). Più avanti come
ingresso: convertitore offline Boutiques → bozza di manifest che rifiuta le `String` senza `value-choices`. NiWrap/Styx
potrebbe avere descrittori per ANTs, FSL, AFNI, FreeSurfer (da verificare copertura e licenza). Prima 5-10 comandi a mano.

## Input, output, catene

- **File singoli:** `inputs.mode: roles` con `max: 1`. "Tutte le T1w della sessione" si rimanda: il batch copre già più
  sessioni.
- **Input dai derivati (nuovo):** un ruolo con `from: derivative`, `pipeline`, `match`, `ext`. Il server cerca solo
  sotto i derivati del dataset, stesso `sub`/`ses`, con READ di chi lancia; più candidati = 400 con l'elenco; i file
  vanno in `kwargs.inputs` (stesso meccanismo del job token); `postResults` deve escluderli da `items`.

```yaml
transform:
  from: derivative
  pipeline: ants-syn
  match: _from-T1w_to-MNI152NLin2009cAsym_mode-image_xfm
  ext: [.h5]
  min: 1
  max: 1
  flag: "-t"
```

- **Template:** nell'immagine del worker, scelti da un enum chiuso con percorsi fissati nel manifest (`paths`), visibili
  all'admin.
- **Catene:** nella prima versione ogni anello è un run separato, concatenato dal client Python con `wait()`. Una catena
  d'uso comune diventa un manifest proprio che chiama lo script dell'immagine (`antsRegistrationSyN.sh`,
  `antsCorticalThickness.sh`). Nessun motore di workflow in Girder.
- **Comandi posizionali** (`ImageMath`, `fslmaths`): segnaposto di ruolo in `command`, quando arriva il primo.
  `ImageMath`: un manifest per operazione utile.
- **Nomi BIDS-Derivatives:** `derivatives/<tool>[-variante]/sub-XX/ses-YY/<datatype>/` con le entità dell'input
  (`..._desc-n4_T1w.nii.gz`, `..._space-MNI152NLin2009cAsym_desc-preproc_T1w.nii.gz`,
  `..._from-T1w_to-MNI152NLin2009cAsym_mode-image_xfm.h5`, `..._desc-brain_mask.nii.gz`). Servono segnaposto
  `{entities}`/`{suffix}`, datatype dall'input, estensioni `.h5 .mat .json .bval .bvec`. Fino ad allora il pilota
  accetta solo T1w, e due T1w (`acq-` diverse) lanciate in momenti diversi si sovrascrivono.
- **Provenienza:** c'è già (`GeneratedBy`, `logs/*_provenance.json`, `Sources`); per le catene `Sources` con URI
  `bids:<pipeline>:...`, `DatasetLinks` e il job d'origine di ogni input derivato.

## Approvazione

Per comando, come oggi; impronta invariata. In blocco solo come comodità: "Approve all new or changed" chiama la rotta
esistente in sequenza. L'admin deve vedere comando, flag e valori ammessi, ruoli di input (grezzi o derivati), output,
percorsi fissi, risorse; elenco per suite con "nuovi / cambiati / invariati" e la differenza per i cambiati. "Test"
propone anche i tool offerti e non assegnati, con "Assign all". Un aggiornamento dell'immagine che non tocca lo YAML
non richiede approvazione: `min_version` in ogni manifest.

## Interfaccia

- **Catalogo** (componente nuovo): per suite e gruppo, ricerca su nome, descrizione, etichette e flag; filtro
  "applicabile a questa sessione". Sostituisce il select del batch; nella sessione restano i tool già eseguiti più
  "Run a tool".
- **Matrice:** colonne solo per i tool con almeno uno stato nel dataset, più scelta manuale.
- **Modulo:** flag accanto alle etichette (c'è già), `advanced` in `<details>`, selettori di file dai `roles` del
  manifest al posto di `FILE_ROLES`.
- **Anteprima della riga di comando:** dal server nel dry-run (`plan.command`), con segnaposto al posto dei percorsi,
  indicativa.
- **Lancio su file:** in `ItemView.vue`, "Run a tool on this image" filtrato per modalità.
- **UI classica:** nasconde i tool con `suite`, nessun investimento.
- **Client Python:** `h.ants.N4BiasFieldCorrection.run(s, shrink_factor=2).wait()`, `h.ants` elenca i comandi,
  `h.ants.search("bias")`; `h.ants_n4.run(s)` resta valido. Un piccolo oggetto `Suite` in `Hive.__getattr__`.

## Sicurezza e risorse

- Restano: argv solo dal manifest nell'immagine, tipi chiusi ricontrollati dal worker, niente testo libero, file scelti
  dal server.
- Da presidiare: input derivati (test di accesso negativi obbligatori); template con percorsi scritti nel manifest;
  esclusi espressioni e script (`3dcalc -expr`, opzioni che caricano file o plugin); mascheratura della riga `Command:`
  con i nuovi segnaposto; il job token leggibile dal tool (bug aperto) pesa di più con molti binari.
- Licenze (da verificare): ANTs Apache 2.0; FSL gratuito solo per uso non commerciale; AFNI GPL; anche i template.
- Risorse per comando (`resources`, filtro `_fits`); thread ANTs con `ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS` e
  `OMP_NUM_THREADS` da `limits.cpus()`; job brevi con KEDA = un pod per job, meglio Deployment o `WORKER_MAX_IDLE`.

## Impatto e passi

File toccati: `manifest.py`, `runner.py`, `rest.py` (alto rischio: input derivati, override per ruoli, `items`,
`DatasetLinks`, anteprima), `pull_jobs.py` e `hive_worker/__init__.py` (alto rischio), `matrix.py`, `cohort.py`,
componenti di `web/`, `web_client/views/manifest.js` di bids_hive, client `girder_bids`, nuovo `ants-worker/`, docs,
guida, CHANGELOG. `worker_entry.py`, Celery, lease, token e reaper non cambiano.

| # | Passo | Stima | Rischio |
|---|---|---|---|
| 0 | Immagine `ants-worker` + `ants-n4` con lo schema di oggi, test, prova vera | S | flag sbagliati, utente non root |
| 1 | `WORKER_MANIFEST_DIR`, thread dal cgroup, "Assign all" e "Approve all" con dettagli | M | approvare senza leggere |
| 2 | `suite`, `cli` estesa, nomi con entità e datatype, 4-5 comandi autonomi | M-L | nomi non BIDS |
| 3 | Catalogo nell'app, matrice filtrata, selettori dai `roles`, `advanced`, anteprima | L | UX |
| 4 | Client Python `h.ants.X` | S | collisioni di nomi |
| 5 | Input dai derivati, `antsApplyTransforms`, `DatasetLinks` | L | accesso ai file |
| 6 | Secondo lotto e seconda suite; segnaposto di ruolo, convertitore Boutiques | M per lotto | licenze, manutenzione |

S 15-30 min, M 30-60 min, L 1-2 h di lavoro degli agenti, senza build, prove su dati veri e decisioni. Il passo 0
misura il costo di un comando (annotarlo in `docs/lezioni-worker.md`).

## Da chiedere al researcher-tester

1. Quali 10 comandi userebbe nel primo mese, in quali catene?
2. Parte dal comando o dall'immagine?
3. Raggruppamento per suite o per compito?
4. Cerca per nome, per flag o per descrizione?
5. Quali opzioni subito, quali in "avanzate"?
6. Anteprima del comando copiabile ed eseguibile in locale, o basta per controllare?
7. File, sessione o batch? Con più T1w, scelta manuale o tutte?
8. Catene nell'interfaccia o bastano in Python?
9. `derivatives/ants-n4/` o `derivatives/ants/`?
10. Passi intermedi nella matrice?
11. Quali opzioni mancanti lo farebbero tornare alla CLI?

## Decisioni aperte per l'utente

- Quale suite per prima (proposta: ANTs).
- "Tutti i comandi" come catalogo curato e ampliabile, senza testo libero?
- Cartella per comando (proposta) o per suite (richiede di rifare le varianti)?
- FSL: uso compatibile con la licenza non commerciale?
- Approvazione in blocco con i dettagli, o una per una?
- Chi mantiene i manifest quando cambia la versione della suite?

Non verificato: nessun comando delle suite eseguito; flag ANTs, Boutiques, NiWrap e licenze sono a memoria.

## Decisione dell'utente (2026-12-27)

Non si parte da ANTs né da una suite precisa. L'obiettivo è che **aggiungere** un tool o una suite qualsiasi sia
facile: solo manifest (più l'immagine del worker), nessun codice nel server, nel worker, nell'app o nel client.
Quindi il lavoro è rendere generici i pezzi oggi cablati, provandoli con i tool esistenti (MRIQC, FreeSurfer, LST-AI)
e con manifest finti nei test, senza un'immagine nuova:

1. app e client guidati solo dal manifest: selettori di file dai `roles` (togliere `FILE_ROLES` di `launch.js`),
   catalogo con ricerca al posto delle liste fisse, matrice con le sole colonne usate, `advanced`, anteprima del
   comando dal dry-run;
2. schema del manifest: `suite` (raggruppamento), `cli` con maiuscole e punto, nomi degli output con le entità
   dell'input, datatype dall'input, estensioni in più;
3. worker: `WORKER_MANIFEST_DIR`, thread dal cgroup per ogni tool;
4. admin: tool offerti dal worker proposti nel Test ("Assign all"), dettagli del manifest prima dell'approvazione,
   approvazione in blocco;
5. dopo: input dai derivati (catene), segnaposto posizionali, convertitore Boutiques.

La prova finale della facilità è aggiungere un tool nuovo scrivendo solo il manifest (come LST-AI ha misurato il
worker), annotando il costo in `docs/lezioni-worker.md`.

## Parere del researcher-tester (2026-12-27, da lettura del codice)

- Gli input dai derivati servono presto: applyTransforms, eddy, dtifit e quasi ogni catena li richiedono.
- `cli` deve ammettere nomi che iniziano con una cifra o con `@` (`3dSkullStrip`, `@SSwarper`).
- Raggruppamento per compito (vocabolario chiuso in `suite.group`), con la suite come filtro e badge.
- Ricerca per nome (anche parziale), poi descrizione e sinonimi; per flag quasi mai.
- Opzioni che cambiano il risultato subito; in "avanzate" seed, precisione, verbose, timeout; default visibile e
  "N modificate" sul gruppo chiuso.
- Anteprima copiabile ed eseguibile in locale, con percorsi BIDS relativi, versione e immagine; nel log resta mascherata.
- Più T1w: mai scelta silenziosa; il dry-run elenca le sessioni ambigue e si sceglie una regola o il file.
- Catene in Python con `wait()`; in interfaccia basta scegliere il derivato di un run precedente.
- Cartella per comando (`ants-n4/`), con `Sources` e `GeneratedBy` corretti.
- Matrice: colonne solo per ciò che si è lanciato, nascondibili e raggruppabili per compito.
- Catalogo a pagina intera: ricerca con il focus, filtri (compito, suite, applicabile), riga con comando, frase, input,
  output, versione; non applicabili visibili e disabilitati con il motivo; recenti e preferiti in cima; "riapri con
  questi parametri".
- Prova di facilità: un manifest finto con due ruoli multipli, un input da derivato, un nome come `3dSkullStrip` e 30
  parametri, gestito da app e client senza codice.
- Opzioni senza le quali tornerebbe alla CLI: maschere d'ingresso, template e prior propri, preset di metrica/schema per
  `antsRegistration`, file di `eddy` (`--acqp`, `--index`, `--slspec`), seed.
