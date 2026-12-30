# Batch e guasti (C2, C3, C5-C9)

- `batch_run.py`: batch di un tool sulle unità di `ds004199-a2`, seguito fino alla fine con i tempi dei job (C2,
  C3, C5, e il carico di C6-C8).
- `batch_cancel.py` (C9): batch MRIQC su 6 soggetti, annulla un job in esecuzione e poi il batch.
- `fault.sh`: un guasto con `batch_run.py` in corso. `c6` uccide un pod MRIQC occupato, `c7` gli toglie la rete per
  `OFFLINE` secondi (default 480, oltre la lease), `c8` riavvia Girder.

**Prerequisiti**: D1 su `a2`, manifest approvato, Secret `openneuro-uploader`, nessun altro job; KEDA per i pod.

```bash
J=deploy/k8s/jobs
ARGS="n=4" $J/client-run/run.sh <ctx> $J/batch/batch_run.py
$J/batch/fault.sh <ctx> c6
$J/client-run/run.sh <ctx> $J/batch/batch_cancel.py
```

| `ARGS` di `batch_run.py` | Default |
|---|---|
| `tool` (`mriqc`, `freesurfer`, `lstai`) | `mriqc` |
| `n` soggetti (0 = tutti) | 0 |
| `variant` | `t<istante>` |
| `batch` | segue soltanto un batch già lanciato |
| `min` quota minima di bersagli completati | 0.98 (soglia di C2) |

**Esito**: `batch_run.py` stampa una riga `CSV,` per job e un JSON; esce 1 sotto `min` (i bersagli rifiutati al
lancio contano come falliti). `batch_cancel.py` esce 1 se un annullamento impiega 60 s o più, se un job non risulta
annullato o se sotto `sub-*` della variante ci sono derivati. In C6-C9 guardare anche job persi o doppi. In locale:
`--selftest`.

**Crea**: job e derivati nella variante, che restano. `fault.sh c7` crea la NetworkPolicy `fault-c7` e la toglie
all'uscita; `c8` interrompe l'interfaccia per 1-2 minuti.

Annotare i digest delle immagini usate
(esiti: vedi il paper, Table 1 e materiale supplementare).
