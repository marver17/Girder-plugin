# C11: equivalenza di MRIQC fra piattaforma e riga di comando

Primi 10 soggetti di `OpenNeuro/ds004199-a2`, T1w. `run.sh` lancia il Job `c11-cli`: 30 pod (3 corse indipendenti
per soggetto, fino a 20 in parallelo) con l'immagine `mriqc-worker` per digest, il comando del manifest `mriqc` e i
parametri di C2. Ogni pod stampa gli IQM della sua corsa e quelli della piattaforma (`derivatives/mriqc-c2all`).

**Prerequisiti**: C2 completata (variante `c2all`); Secret `openneuro-uploader` (letto solo dall'initContainer);
soglie di `docs/preparazione-test-alfa2.md` **approvate prima di lanciare**.

| Variabile | Valore |
|---|---|
| `NODES` | obbligatoria: nomi dei nodi su cui lanciare (etichetta `kubernetes.io/hostname`), separati da virgole |
| `MRIQC_IMAGE` | immagine per digest; default: quella di un pod `mriqc-pull` ancora presente |
| `RUNS` | corse per soggetto, default 3 (con 2 si usa `compare.py`) |

```bash
NODES=<nodo-a>,<nodo-b> deploy/k8s/jobs/c11-cli/run.sh <ctx>    # --dry-run per il solo controllo lato server
kubectl --context <ctx> -n neurogirder get pods -l c11=cli
mkdir -p "$OUT" && for p in $(kubectl --context <ctx> -n neurogirder get pods -l c11=cli -o name); do
  kubectl --context <ctx> -n neurogirder logs "$p" -c mriqc > "$OUT/${p#pod/}.log"; done
python3 deploy/k8s/jobs/c11-cli/compare_n.py "$OUT"      # secondo argomento: soggetti attesi (10)
kubectl --context <ctx> -n neurogirder delete job/c11-cli configmap/c11-cli
```

**Esito**: `compare_n.py` stampa PASS o FAIL ed esce 1 con FAIL o se mancano soggetti o corse
(`--selftest` senza cartella).

**Crea**: ConfigMap `c11-cli` (e `client-run-girder-bids` se manca) e il Job; nulla su Girder. I pod usano
`emptyDir` e fino a 15 GiB di disco effimero ciascuno.

`c11_girder.py` senza `SUBJECT`, lanciato con `../client-run/run.sh <ctx> c11_girder.py`, scarica configurazione,
log, provenienza e tempi dei job della piattaforma (Job `client-c11-girder`).

Scrivere nel registro delle prove (`docs/registro-test-alfa.md`) il digest di `mriqc-worker` stampato da `run.sh`.
