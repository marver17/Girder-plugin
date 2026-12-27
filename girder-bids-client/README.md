# girder_bids

Client Python per i plugin BIDS di Girder (`bids_hive`, `bids_import`), costruito sopra `girder_client`.
Si lancia dal proprio PC, il calcolo gira sui worker registrati in Girder.

```bash
pip install ./girder-bids-client
export GIRDER_API_URL=http://localhost:8080/api/v1
export GIRDER_API_KEY=...          # API key creata in Girder, mai nel codice
```

```python
import girder_bids

h = girder_bids.connect()                      # o connect(url, api_key=...) / connect(url, token=...)
ds = h.dataset("/collection/X/ds001")          # percorso Girder o id
ses = ds.subject("01").session("01")           # con o senza prefisso sub-/ses-

run = h.mriqc.run(ses, modality="T1w")         # un job
run.wait()                                     # JobFailed se error/cancelled; wait(timeout=3600)
run.results()["modalities"]["T1w"]             # metriche
run.download("./out")                          # sub-01/ses-01/... e i report alla radice

batch = h.mriqc.run(ds)                        # soggetto o dataset: un job per sessione (o soggetto senza sessioni)
batch.wait(); batch.runs; batch.skipped

for u in ds.units():                           # sessioni, e soggetti senza ses- (u.label is None)
    h.mriqc.run(u)                             # un job (Run) per unita'

h.datasets(name="study")                       # dataset indicizzati
v = h.validate(ds).wait()                      # bids-validator
v.results()["valid"]

h.gc                                           # il GirderClient sottostante, per tutto il resto
```

Le attese (`wait`) e `status()` ritentano da sole sugli errori transitori di Girder (5xx, connessione, timeout):
attese crescenti fino a 60 s, per 15 minuti (`wait(..., retry_for=SECONDI)`, `0` per non ritentare). I 4xx escono
subito; il lancio, l'annullamento e il download non vengono ritentati. Il job intanto continua sul server.

## Riga di comando

`pip install` mette anche il comando `girder-bids`, sopra la stessa API Python.

```bash
export GIRDER_API_URL=https://girder.example.org/api/v1        # o --api-url
export GIRDER_API_KEY=...                                      # o GIRDER_TOKEN; senza, le chiede al terminale

girder-bids upload ./ds001 /collection/X [--name ds001] [--no-validate] [--prune] [--quiet]
girder-bids validate /collection/X/ds001 --wait                # riepilogo e dove sta il report
girder-bids datasets [--name study]
girder-bids tools                                              # tool approvati
girder-bids tools mriqc                                        # parametri, come un --help
girder-bids run mriqc /collection/X/ds001/sub-01/ses-01 --modality T1w --modality T2w --wait
girder-bids run mriqc /collection/X/ds001 --despike --nprocs 4           # soggetto o dataset: batch
girder-bids run mriqc-group /collection/X/ds001 --wait                   # tool sull'intero dataset
girder-bids run freesurfer SESSION_ID --directive=-all --flags=-qcache --t1w FILE_ID
girder-bids job JOB_ID [--wait] [--log [--tail 50]]           # anche con l'id di un batch
girder-bids cancel JOB_ID | BATCH_ID
girder-bids download-derivatives /collection/X/ds001 mriqc ./out
```

I parametri di `run` vanno **dopo** il bersaglio e seguono il manifest: `--nome valore` (vale anche con `-` al
posto di `_`), `--flag`/`--no-flag` per i booleani, opzione ripetuta per le liste; i valori che iniziano con
`-` si scrivono `--nome=-valore`. `--wait-timeout` e' il limite dell'attesa del client, `--timeout` quello del
tool. `--json` scrive un solo documento JSON su stdout, `--debug` mostra la traccia.

| Codice | Significato |
|---|---|
| 0 | tutto bene (anche: dataset pubblicato senza validatore disponibile, con "validation not run") |
| 1 | errore: permessi, rete, job fallito o annullato, attesa scaduta, ripresa di un upload che richiede `--prune` |
| 2 | uso sbagliato: opzione, parametro, nome o tool non valido, credenziale sulla riga di comando |
| 3 | validazione non superata (`validate`/`run bids-validator` con `--wait`); per `upload` il dataset **e' pubblicato** ma ha errori o la validazione non si e' conclusa |
| 130 | interrotto con Ctrl-C (i job lanciati continuano) |

Le credenziali non si passano mai come argomento (finirebbero in `ps` e nella history): le opzioni il cui nome
contiene `key`, `token`, `pass`, `secret`, `auth` o `cred` sono rifiutate. Un parametro di un tool con uno di
questi nomi, o con il nome di un'opzione di `girder-bids` (`force`, `wait`, `json`...), si passa solo da Python. Il certificato HTTPS e' sempre verificato; con una CA interna impostare
`REQUESTS_CA_BUNDLE`. Nei messaggi d'errore le etichette sub-/ses- sono oscurate; `job --log`, gli avvisi di
struttura di `upload` e l'elenco dei file in `--json` non lo sono.

## Montare una cartella (sola lettura)

Per aprire i dati con ITK-SNAP o altri programmi come se fossero sul disco, senza scaricare tutto.

```bash
pip install './girder-bids-client[mount]'          # aggiunge mfusepy
mkdir ~/ds001
girder-bids mount /collection/X/ds001 ~/ds001      # torna subito; --foreground per restare (Ctrl-C smonta)
itksnap -g ~/ds001/sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz
girder-bids umount ~/ds001                         # oppure fusermount3 -u ~/ds001
```

```python
with h.mount("/collection/X/ds001", "./ds001") as m:    # anche h.mount(ses, ...); m.close() senza `with`
    ...                                                 # smontato anche se Python esce o viene ucciso
```

Opzioni: `--cache-dir DIR`, `--cache-size 2G`, `--keep-cache` (in Python `cache_dir=`, `cache_size=`,
`keep_cache=`), `--debug`.

**Cosa si vede.** La radice e' la cartella indicata (non si risale ai genitori, nessun link simbolico), con i
soli contenuti che l'utente puo' leggere. Le cartelle restano cartelle; i file di ogni item stanno direttamente
nella cartella, col nome del file (il nome dell'item non conta): NIfTI e sidecar raggruppati in un item appaiono
affiancati, come in BIDS. Con due voci omonime la cartella vince sui file; tra file vince quello il cui item ha
lo stesso nome, poi il piu' vecchio; gli altri diventano `nome~<id file>.estensione`. Non si mostrano i nomi non
sicuri, con le stesse regole su ogni sistema (`..`, `/ \\ : < > " | ? *`, caratteri di controllo, punto o spazio
finale, nomi riservati di Windows come `CON`, oltre 255 byte), i file-link di Girder e i file di
dimensione ignota (in quei casi un avviso con l'id).

**Letture.** Blocchi da 4 MiB con HTTP Range su `GET file/:id/download`; di base restano in memoria (al massimo
32 MiB), con `--cache-dir` su disco fino a `--cache-size` (si scarta il meno usato; il limite vale per ogni mount,
anche se piu' mount condividono la stessa `--keep-cache`). La cartella di cache non deve essere scrivibile da
altri utenti (non `/tmp`). Ogni apertura richiede il
documento del file al server: permesso ricontrollato e versione nuova se il file e' cambiato. L'elenco di una
cartella vale 30 secondi. Ogni scrittura da' `EROFS`; token scaduto o permesso tolto danno `EACCES` (con un
avviso), rete, server o nessuna risposta per 60 secondi `EIO`. Un file cambiato sul server mentre e' elencato da'
`EIO` una volta: riaprirlo.

**Smontaggio.** `girder-bids umount` su Linux smonta solo i mount `girder-bids` (lo verifica in
`/proc/self/mountinfo`); su macOS non c'e' il controllo e smonta qualunque cosa sia in quel punto. Un mount fatto
da Python si chiude anche se il processo muore (kernel Jupyter ucciso, `kill -9`); quello della CLI in background
resta finche' non si smonta.

**Requisiti.** Provato solo su Linux, e li' solo senza mount vero (vedi sotto).

| Sistema | Serve | Smontare | Stato |
|---|---|---|---|
| Linux | `/dev/fuse`, libfuse, `fusermount3` (pacchetto `fuse3`) | `girder-bids umount` | logica e letture provate |
| macOS | macFUSE o FUSE-T | `girder-bids umount` (`umount`) | non provato |
| Windows | WinFsp; il mountpoint **non** deve esistere | fermare il processo (`--foreground` e Ctrl-C) | non provato |

Su Ubuntu recente AppArmor permette il mount solo sotto la propria home, `/tmp`, `/mnt`, `/media` e
`/run/user`, e puo' bloccarlo se si lancia dal terminale di un'applicazione snap (es. VS Code): usare un
terminale normale. Senza driver FUSE (PC gestito, niente diritti) il ripiego e' scaricare solo cio' che serve:
`ds.download_derivatives(tool, dest)` o `h.gc.downloadFolderRecursive(folder_id, dest, sync=True)` (che pero' mette
i file di un item con piu' file in una cartella col nome dell'item).

**Limiti.** Un solo thread: una richiesta lenta blocca le altre (al massimo 60 secondi senza risposta); la
prima apertura di una cartella costa una richiesta per item; il token e' quello del lancio (scaduto: smontare e
rimontare). In background i messaggi vanno sul terminale da cui si e' lanciato, se lo e'; altrimenti si perdono
(usare `--foreground`). Se e' il processo del mount a essere ucciso con `kill -9` restano il mountpoint morto
(`girder-bids umount`) e la cache su disco, rimossa dal mount successivo con la stessa `--cache-dir` (quella di
`--keep-cache` resta).

**Dati clinici.** Cio' che si legge dal mount sono dati di pazienti: lo vede solo l'utente che ha montato
(niente `allow_other`), ma i programmi che aprono i file possono farne copie (file recenti, miniature,
indicizzatori). Di base il client non scrive nulla su disco; con `--cache-dir` usa una sottocartella privata
(0700, file 0600; su Windows valgono i permessi del profilo), cancellata allo smontaggio salvo `--keep-cache`.
Su Windows fermare un mount in background non cancella la cache (lo fa il mount successivo). Nei log del mount solo id, mai nomi, anche con
`--debug` (che aggiunge id file e intervalli letti).

`run` su un soggetto o un dataset stampa, per ogni job, `sub-XX/ses-YY`, cartella e id del job (`--mask`
oscura le etichette, anche in `job BATCH_ID`). `download-derivatives` esce con 1 se non c'e' nessun risultato.
`h.job(batch_id)` / `h.batch(batch_id)` riagganciano un batch. `h.datasets()` non elenca i derivati
(`datasetType="derivative"` per averli).

## Cambiamenti in 0.4.0

- `girder-bids mount` / `umount` e `h.mount(...)`: cartella Girder montata in sola lettura (extra `[mount]`).

## Cambiamenti in 0.3.0

- **corretto un errore che perdeva file alla ripresa di un upload** (0.2.0): un file cambiato in locale, gia'
  nello staging, veniva cancellato invece che sostituito. Un dataset pubblicato con la 0.2.0 dopo aver ripreso
  un upload con file modificati va controllato (file mancanti);
- la ripresa di un upload non cancella piu' dallo staging i file assenti in locale senza `prune=True` / `--prune`;
- comando `girder-bids` (vedi sopra);
- `history()` usa `GET bids_hive/folder/:id/jobs`: elenca i job di **tutti** gli utenti sulle cartelle
  leggibili, con il loro login in `user`; `params` e' disponibile anche senza essere admin; nuovi campi
  `updated`, `superseded_by`, `batch_id`; argomento `limit` (predefinito 50, massimo 500). I job lanciati prima
  che il server registrasse il bersaglio non compaiono;
- `JobAlreadyActive.job_id` viene dalla risposta del server; le voci saltate di un batch hanno `activeJobId`;
  le eccezioni hanno `.extra`;
- tool di livello dataset: `h.mriqc_group.run(ds)` (ritorna una `DatasetRun`), `h.bids_validator.run(ds)`
  equivale a `h.validate(ds)` (prima dava `ToolNotAvailable`). `run.download()` di mriqc-group scarica i
  `group_*` e il log del job; tutto `derivatives/mriqc/` con `ds.download_derivatives("mriqc", dest)`;
- `modality` accetta una lista se il manifest ha `multiple: true` (`h.mriqc.run(ses, modality=["T1w", "T2w"])`);
  senza `multiple` se ne accetta una sola (`ParameterError`);
- derivati MRIQC 26: il download di una sessione prende anche `sub-X/figures/` e `logs/config-*.toml` (questi
  non dicono di che sessione sono: si scaricano tutti, anche quelli di altri soggetti, finche' il worker non li
  nomina con sessione o job). Il `+iqms.json` non contiene piu' i valori: leggerli da
  `run.results()["modalities"]` (o dal `.parquet`).

## Cambiamenti in 0.2.0

Rispetto a 0.1.0, da controllare negli script esistenti:

- `Tool.params` e' un metodo: `h.mriqc.params()`;
- il bersaglio di `run` e' solo posizionale: `h.mriqc.run(ses)`, non `run(target=ses)`;
- un batch su un dataset in sola lettura solleva `PermissionDenied` (prima `NotFound`);
- `JobFailed` non mette piu' il log nel messaggio: `e.log_tail`;
- i `repr` mostrano nomi ed etichette invece dei soli id.

## Caricare un dataset

```python
ds = h.upload("./ds001", "/collection/X")      # collection o cartella; name="..." per cambiare nome
ds.warnings                                    # avvisi sulla struttura (stampati, non bloccano)
ds.validation.wait().results()["valid"]        # bids-validator, lanciato dopo la pubblicazione
```

I file passano da uno staging privato e compaiono nella destinazione solo alla pubblicazione. Se si
interrompe, lo stesso comando riprende: i file gia' arrivati si saltano (il file interrotto riparte da capo).
Se lo staging contiene file che in locale non ci sono, ci si ferma con `Conflict` senza toccare nulla (potrebbero
essere l'unica copia, o la cartella locale quella sbagliata): con `prune=True` (`--prune`) si cancellano dallo
staging. Senza sha512 dal server un file si considera gia'
arrivato se ha la stessa dimensione ed e' stato modificato almeno 5 minuti prima del caricamento. Se
l'interruzione e' avvenuta durante la pubblicazione, a cartella gia' spostata, il comando ripete solo la
pubblicazione: si pubblica lo staging com'era, senza le modifiche locali successive (`ds.repeated_promotion`
vale `True` e c'e' un avviso nel log). Una pubblicazione interrotta di un altro utente con lo stesso nome dà
`Conflict`. Cartelle nascoste e file di sistema non vengono caricati; due link alla stessa cartella sono un
errore. `validate=False` salta la validazione, `verbose=False` non stampa nulla.

## Riprendere, controllare, scaricare

```python
run = h.job("6b2b...")                         # riaggancio da un id (anche dopo aver chiuso Python)
ses.runs(); ses.run_of("recon_all")            # ultimo job di ogni tool sulla sessione
try:
    h.mriqc.run(ses)
except girder_bids.JobAlreadyActive as e:
    run = h.job(e.job_id)

run.wait(verbose=True)                         # stampa avanzamento e righe nuove del log
print(run.log(tail=50))                        # log del job (solo chi l'ha lanciato e gli admin)

try:
    batch.wait()
except girder_bids.BatchFailed as e:
    for t in e.failed:
        print(t["session"], t["status"], t["message"])   # "sub-01/ses-02" ...

ds.history()                                   # anche ses.history("mriqc"): lista di dizionari
ds.download_derivatives("freesurfer", "./out") # tutta derivatives/freesurfer/ del dataset
```

`JobFailed.log_tail` ha le ultime 20 righe del log (etichette sub-/ses- oscurate), fuori dal messaggio
dell'eccezione. Attenzione: `wait(verbose=True)`, `run.log()`, i `repr` degli oggetti e `history` mostrano
etichette dei soggetti e log **non oscurati**: controllare prima di incollarli in un ticket. `batch.results()` e
`batch.download()` comprendono anche le sessioni saltate perche' gia' completate, con un avviso: possono
venire da lanci con parametri diversi (`batch.skipped` dice quali).

`history` richiede READ sulla cartella e mostra i job di chiunque li abbia lanciati; `version` c'e' per i job
che l'hanno registrata. Lo storico di un dataset comprende anche i job sull'intero dataset (validazione,
mriqc-group), con `session` = percorso del dataset; quello di un soggetto o di una sessione no.

## Varianti e sostituzione

Ogni configurazione scrive in un dataset derivato suo: `derivatives/<tool>/` coi parametri di default,
`derivatives/<tool>-<variante>/` altrimenti (senza `variant` il nome e' l'impronta dei parametri):

```python
run = h.freesurfer.recon_all(ses, variant="t3", three_t=True)   # senza variant: derivatives/<tool> coi default
h.freesurfer.recon_all(ses, variant="t3", replace=True)          # solo il nome: stessi parametri
ds.download_derivatives("freesurfer", "./out", variant="t3")     # variant obbligatoria se ce n'e' piu' d'una
```

Se la variante ha gia' risultati per la sessione il lancio solleva `ResultsExist` (`e.extra["existing"]`: job,
date, file cambiati a mano); `replace=True` li sovrascrive. Da riga di comando: `--variant`, `--replace`.
Lo stesso per una sessione con risultati di prima delle varianti (`derivatives/<tool>/`) se `variant` manca:
`e.extra["existing"]` e' `None` e i dettagli sono in `e.extra["legacy"]` (`jobId`, `finished`, `folder`).
Vale anche per `h.mriqc_group.run(ds, variant=...)`; `variant="-"` e' `derivatives/mriqc` di prima delle varianti.

## Usare un tool come da riga di comando

Se il manifest dichiara il nome del comando (`cli`), il tool ha un metodo con quel nome (`-` e `.` diventano
`_`), equivalente a `run`. I parametri dipendono dal manifest approvato sul server:

```python
h.freesurfer.usage()                           # come --help: nome Python, flag CLI, tipo, default, valori
help(h.freesurfer.recon_all)                   # lo stesso testo
h.freesurfer.params()                          # le specifiche come dizionario

run = h.freesurfer.recon_all(ses, directive="-all", openmp=8, three_t=True, flags=["-qcache"])
run.command()
# 'recon-all -s <subject> -i <T1w> [-T2 <T2w> -T2pial] [-FLAIR <FLAIR> -FLAIRpial] -all -openmp 8 -3T
#  -no-isrunning -qcache'
run.wait(); run.download("./out")              # out/sub-01_ses-01/{mri,surf,stats,...} e out/logs/
```

`out/` si usa come una `SUBJECTS_DIR`: `out/sub-01_ses-01/` e' la cartella del soggetto con i nomi originali di
FreeSurfer. Se l'output supera il limite del manifest arrivano solo stats e log (il client lo avvisa).

I file di input li sceglie il server per modalita'; per deciderli, id di file o di item (solo su una sessione):

```python
h.freesurfer.recon_all(ses, t1w=file_id, t2w=item_id)
h.freesurfer.recon_all(ses, t1w=[id1, id2])    # con piu' file si usano solo quelli passati, in ogni ruolo
```

I tool di una suite (campo `suite` del manifest) si chiamano anche per suite; `h.<tool>` resta valido:

```python
h.ants                                            # elenca i comandi
h.ants.N4BiasFieldCorrection.run(ses).wait()
getattr(h.afni, "3dSkullStrip").run(ses)          # nomi che non sono identificatori Python
```

`girder-bids tools` li raggruppa per suite.

I parametri si passano col nome Python (`openmp`), non col flag (`-openmp`): `usage()` li mostra affiancati e
un nome sbagliato suggerisce quello giusto. `command()` e' indicativa (segnaposto per soggetto e file, flag nell'ordine
del manifest, niente percorsi; `[...]` = solo se la sessione ha quel file): il comando vero lo compone il worker. I valori si controllano prima del lancio,
ma decide il server.

I comandi `h.<tool>` sono i manifest approvati dall'admin (`h.tools()`; `-` diventa `_`). `h.mriqc` in un
notebook mostra i parametri. `force=True` rilancia anche con un job attivo; nel batch le sessioni gia'
completate che hanno gia' i risultati di quella variante si saltano (`skip_completed=False` e `replace=True` per rifarle). Senza `variant` e con i parametri di default si saltano anche quelle completate prima delle varianti.

Con un URL `http://` non locale l'API key e il token viaggiano in chiaro: fuori dal proprio PC usare `https`.

Limiti:

- i job di vecchie run Celery che non registrano la sessione non si
  riagganciano con `h.job` (usare `ses.run_of`);
- i tool di sessione girano sulle cartelle `ses-XX` e sui soggetti `sub-XX` senza sessioni (con `anat/`, `func/`,
  ...): `ds.units()` e `subject.units()` le elencano (`sessions()` elenca solo le `ses-`). `h.<tool>.run(soggetto)`
  e' sempre un `Batch`, anche di un elemento. Un soggetto con sia `ses-` sia cartelle di dati lancia solo le `ses-`;
- i tool di livello dataset accettano solo `timeout`; `h.validate` non accetta parametri (la route di
  `bids_import` usa il timeout del manifest);
- `run.cancel()` usa una route che annulla il job *corrente* della sessione, che puo' essere stato rilanciato
  da altri fra il controllo e la richiesta. `batch.cancel()` annulla solo i job lanciati dal batch;
- `download` cerca i derivati nel dataset BIDS piu' vicino alla sessione: i job di versioni precedenti del
  server lanciati con un'altra radice non sono riconoscibili. Serve READ sulle cartelle fino alla radice del dataset.

## Test

```bash
uv run --extra dev pytest -q                                    # unitari; integrazione saltata
GIRDER_TEST_TOKEN=... uv run --extra dev pytest -q -rs          # anche contro lo stack dev (:8080), token admin
```
