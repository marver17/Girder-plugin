# Controlli sui risultati (B3, B4, C4, V1, P1, Q2)

Si lanciano con [`client-run`](../client-run/README.md) (Secret `openneuro-uploader`, dataset `ds004199-a2`), tranne
`q2_auc.py`. Escono 1 se il criterio non è rispettato; ognuno (salvo `count_t1_flair.py`) ha `--selftest`.

| Script | Prova | Prerequisiti | Passa se | Cosa crea |
|---|---|---|---|---|
| `b3_provenance.py` | B3: dal derivato a job, versione, parametri e input | C2 (`ARGS="variant=..."`, default `c2all`) | 20 file su 20 | nulla |
| `b4_refused.py` | B4: lancio su `derivatives/` rifiutato | C2 | HTTP 400 (dryRun) | nulla |
| `c4_rerun.py` | C4: rilancio saltato, parametri nuovi a parte, stesso nome rifiutato | C2 | i tre esiti attesi | variante `c4x<istante>` su 3 soggetti |
| `v1_cohort.py` | V1: la coorte conta le immagini del dataset | C2 | conteggi per suffisso e righe dell'export uguali, soggetti noti (stato MRIQC e IQM solo riportati) | nulla |
| `p1_notebook.py` | P1: lancio, attesa e download dal client | D1 | job `completed` e file scaricati | variante `p1x<istante>` |
| `count_t1_flair.py` | ingressi disponibili per LST-AI | D1 | solo conteggi | nulla |
| `q2_auc.py` | Q2: AUC degli IQM contro i punteggi dei neuroradiologi | vedi sotto | stampa le AUC (nessuna soglia) | nulla |

```bash
J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> $J/checks/v1_cohort.py
kubectl --context <ctx> -n neurogirder logs -f job/client-v1-cohort
```

## Q2: `cohort.csv` e `scores.tsv`

1. `DATASET=ds004173 SUBJECTS=30 deploy/k8s/jobs/openneuro-import/run.sh <ctx>` (diventa `ds004173-30`), poi MRIQC
   sulle T1w.
2. `cohort.csv`: l'export CSV della ricerca per coorte sul dataset, filtro suffisso `T1w` (API:
   `GET bids_hive/cohort/export?rootId=<id del dataset>&suffix=T1w`).
3. `scores.tsv`: il file `derivatives/scores.tsv` del dataset, scaricato da Girder.
4. `python3 deploy/k8s/jobs/checks/q2_auc.py cohort.csv scores.tsv`

Annotare i digest delle immagini usate
(esiti: vedi il paper, Table 1 e materiale supplementare).
