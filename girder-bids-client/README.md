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

batch = h.mriqc.run(ds)                        # soggetto o dataset: un job per sessione
batch.wait(); batch.runs; batch.skipped

h.datasets(name="study")                       # dataset indicizzati
v = h.validate(ds).wait()                      # bids-validator
v.results()["valid"]

h.gc                                           # il GirderClient sottostante, per tutto il resto
```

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
interrompe, lo stesso comando riprende: i file gia' arrivati si saltano (il file interrotto riparte da capo) e
dallo staging si toglie cio' che in locale non c'e' piu'. Senza sha512 dal server un file si considera gia'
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

`history` mostra solo cio' che Girder restituisce all'utente. `user` e' il proprio login o `None` (job di un
altro: il server non dice di chi); `params` c'e' per i job lanciati in batch da se' (per gli admin, per tutti);
`version` solo per l'ultimo job di ogni tool sulla sessione.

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

I parametri si passano col nome Python (`openmp`), non col flag (`-openmp`): `usage()` li mostra affiancati e
un nome sbagliato suggerisce quello giusto. `command()` e' indicativa (segnaposto per soggetto e file, flag nell'ordine
del manifest, niente percorsi; `[...]` = solo se la sessione ha quel file): il comando vero lo compone il worker. I valori si controllano prima del lancio,
ma decide il server.

I comandi `h.<tool>` sono i manifest approvati dall'admin (`h.tools()`; `-` diventa `_`). `h.mriqc` in un
notebook mostra i parametri. `force=True` rilancia anche con un job attivo; nel batch le sessioni gia'
completate si saltano (`skip_completed=False` per rifarle).

Con un URL `http://` non locale l'API key e il token viaggiano in chiaro: fuori dal proprio PC usare `https`.

Limiti:

- i job dei tool non ancora migrati a manifest (coda Celery) non registrano la sessione: `h.job` non li
  riaggancia (usare `ses.run_of`) e nello storico compare solo l'ultimo per sessione;
- il server esegue i tool solo su cartelle `ses-XX`: un dataset senza sessioni non e' lanciabile;
- `bids-validator` e' un manifest di livello dataset, si usa con `h.validate`. I tool di sessione descritti
  da manifest stanno arrivando lato server: oggi un tool del catalogo che il server non lancia per sessione
  da' `ToolNotAvailable`, e un tool senza manifest approvato non compare;
- `run.cancel()` e `batch.cancel()` usano route che annullano il job *corrente* della sessione, che puo'
  essere stato rilanciato da altri (le route non accettano `job_id`);
- `download` cerca i derivati nella radice predefinita del server: un job lanciato altrove con una radice
  esplicita (`derivativesRootId`) non e' riconoscibile. Serve READ sulle cartelle fino alla radice del dataset.

## Test

```bash
uv run --extra dev pytest -q                                    # unitari; integrazione saltata
GIRDER_TEST_TOKEN=... uv run --extra dev pytest -q              # anche contro lo stack dev (:8080), token admin
```
