# Upload e validazione (D2-D5)

| Script | Prova | Passa se | Cosa crea e cancella |
|---|---|---|---|
| `d3_index.py` | D2, D3: validazione e indice contro `participants.tsv` | validazione `completed` e indice coincidente | rifà l'indice del dataset |
| `d4_resume.py` | D4: upload di 5 soggetti interrotto e ripreso | interruzione a metà, nessun doppione, file identici | cartella privata `test-d4` e staging, cancellati alla fine |
| `d5_defects.py` | D5: 4 difetti seminati in 5 soggetti | 4 su 4 trovati | cartella `test-d5` e staging mai pubblicato, cancellati alla fine |

`d4_resume.py` e `d5_defects.py` **rifiutano di partire** se `test-d4` (o lo staging `d4-resume`) o `test-d5`
esistono già nello spazio del ricercatore: controllarli e cancellarli a mano.

**Prerequisiti**: D1 sulla copia `a2` (`DATASET_NAME=ds004199-a2 deploy/k8s/jobs/openneuro-import/run.sh <ctx>`);
plugin `bids_import` installato; worker bids-validator registrato e approvato; Secret `openneuro-uploader`.

```bash
J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> $J/d-upload/d4_resume.py
kubectl --context <ctx> -n neurogirder logs -f job/client-d4-resume
```

**Esito**: una riga JSON per prova; il Job fallisce se il criterio non è rispettato. Le etichette `sub-` sono
mascherate. In locale: `python3 <script> --selftest`.

Scrivere nel registro delle prove (`docs/registro-test-alfa.md`) i digest delle immagini usate (validatore compreso).
