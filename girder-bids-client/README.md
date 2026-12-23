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

I comandi `h.<tool>` sono i manifest approvati dall'admin (`h.tools()`; `-` diventa `_`). `h.mriqc` in un
notebook mostra i parametri. `force=True` rilancia anche con un job attivo; nel batch le sessioni gia'
completate si saltano (`skip_completed=False` per rifarle).

Con un URL `http://` non locale l'API key e il token viaggiano in chiaro: fuori dal proprio PC usare `https`.

Limiti:

- il server esegue i tool solo su cartelle `ses-XX`: un dataset senza sessioni non e' lanciabile;
- `bids-validator` e' un manifest di livello dataset, si usa con `h.validate`. I tool di sessione descritti
  da manifest stanno arrivando lato server: oggi un tool del catalogo che il server non lancia per sessione
  da' `ToolNotAvailable`, e `freesurfer`/`lstai`, senza manifest, non compaiono;
- `run.cancel()` e `batch.cancel()` usano route che annullano il job *corrente* della sessione, che puo'
  essere stato rilanciato da altri (le route non accettano `job_id`);
- `download` cerca i derivati nella radice predefinita del server: un job lanciato altrove con una radice
  esplicita (`derivativesRootId`) non e' riconoscibile. Serve READ sulle cartelle fino alla radice del dataset.

## Test

```bash
uv run --extra dev pytest -q                                    # unitari; integrazione saltata
GIRDER_TEST_TOKEN=... uv run --extra dev pytest -q              # anche contro lo stack dev (:8080), token admin
```
