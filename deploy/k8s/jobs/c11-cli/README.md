# C11: equivalenza di MRIQC fra piattaforma e riga di comando

Primi 10 soggetti di `OpenNeuro/ds004199-a2`, T1w. `run.sh` lancia il Job `c11-cli`: 30 pod (3 corse indipendenti
per soggetto, fino a 20 in parallelo) con l'immagine `mriqc-worker` per digest, il comando del manifest `mriqc` e i
parametri di C2. Ogni pod stampa gli IQM della sua corsa e quelli della piattaforma (`derivatives/mriqc-c2all`).

**Prerequisiti**: C2 completata (variante `c2all`); Secret `openneuro-uploader` (letto solo dall'initContainer).

**Criterio usato per il paper** (soglie approvate il 2026-12-30): due corse CLI indipendenti per soggetto (`RUNS=2`,
10 soggetti, 68 IQM) contro la piattaforma. Per ogni coppia soggetto × IQM si calcola la differenza relativa. La
piattaforma è equivalente se (1) la mediana delle differenze piattaforma/CLI non supera il doppio della mediana
CLI-1/CLI-2 e (2) la quota di coppie oltre l'1% non supera quella fra CLI-1 e CLI-2 di più di 5 punti percentuali. Gli
IQM costanti nelle tre corse si riportano a parte; nessun IQM escluso dopo il confronto.

**Variante a tre corse** (`RUNS=3`, `compare_n.py`, non usata per il paper): un valore è "fuori" se dista dalla mediana
delle altre corse più di quanto ne distino loro (tolleranza 1%, `FLOOR`); la piattaforma passa se è fuori non più
spesso della peggiore corsa CLI più 5 punti (`MARGIN`); un IQM fuori in almeno 5 soggetti per la sola piattaforma va
spiegato (`REPEAT`).

| Variabile | Valore |
|---|---|
| `NODES` | obbligatoria: nomi dei nodi su cui lanciare (etichetta `kubernetes.io/hostname`), separati da virgole |
| `MRIQC_IMAGE` | immagine per digest; default: quella di un pod `mriqc-pull` ancora presente |
| `RUNS` | corse per soggetto: 2 per il criterio del paper (`compare.py`), 3 per la variante (`compare_n.py`) |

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

Annotare il digest di `mriqc-worker` stampato da `run.sh`
(esiti: vedi il paper, Table 1 e materiale supplementare).
