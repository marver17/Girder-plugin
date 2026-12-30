# Script del client nel cluster (prove C1, C2, C3, C5)

`run.sh` esegue uno script `girder_bids` in un Job del cluster, come il ricercatore la cui API key è nel Secret
`openneuro-uploader` (chiave `api-key`, lo stesso di [`openneuro-import`](../openneuro-import/README.md)). La chiave
la legge il pod e la manda nel corpo della richiesta: non passa dalla shell dell'operatore. Il pod raggiunge
Girder dall'Ingress con immagine, CA e `hostAliases` del Deployment `girder`; la NetworkPolicy gli lascia solo
quell'uscita. Il pacchetto `girder_bids` viene dalla copia di lavoro, come ConfigMap.

**Prerequisito**: D1 sulla seconda copia, `DATASET_NAME=ds004199-a2 deploy/k8s/jobs/openneuro-import/run.sh <ctx>`:
tutti gli script usano `OpenNeuro/ds004199-a2`.

```bash
J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> $J/client-run/c2_mriqc_batch.py --dry-run    # controllo lato server, non crea nulla
DEADLINE=14400 $J/client-run/run.sh <ctx> $J/client-run/c2_mriqc_batch.py
ARGS="n=20 variant=x" $J/client-run/run.sh <ctx> $J/batch/batch_run.py
kubectl --context <ctx> -n neurogirder logs -f job/client-c2-mriqc-batch
kubectl --context <ctx> -n neurogirder delete job/<nome> configmap/<nome>    # prima di rilanciare lo stesso script
```

| Variabile | Valore |
|---|---|
| `ARGS` | `chiave=valore ...`, passati allo script in `SCRIPT_ARGS` (per [`batch_run.py`](../batch/README.md)) |
| `DEADLINE` | secondi di vita del Job, default 7200: un batch più lungo va avanti in Girder ma il client viene ucciso |

| Script | Prova | Cosa fa |
|---|---|---|
| `c1_mriqc.py` | C1 | MRIQC su una T1w, `nprocs=1`, aspetta la fine |
| `c1b_mriqc.py` | C1b | stesso soggetto con 4 CPU e `force`: rifiutato (409), i derivati esistono |
| `c2_mriqc_batch.py` | C5-A | batch MRIQC sui primi 20 soggetti, variante `c2` |
| `c5b_mriqc_batch.py` | C5-B | gli stessi 20, variante `c5b` (pod dimensionati diversamente) |
| `c2all_mriqc_batch.py` | C2 | tutti i soggetti, variante `c2all` |
| `c3_freesurfer_batch.py` | C3 | recon-all `-all` sui primi 4 soggetti, variante `c3` |
| `batch_status.py` | | conteggi per stato di un batch (`BATCH` in testa) |
| `batch_wait.py` | | segue un batch già lanciato fino alla fine, ritentando sugli errori di Girder |

**Esito**: log del Job. Criteri (esiti: vedi il paper, Table 1 e materiale supplementare):

- C1: successo, log completo, risultati nel viewer; si misurano tempo, RAM e CPU di picco, GB prodotti.
- C2: almeno 98% di successo, ogni fallimento con causa leggibile, nessun job che resta RUNNING/QUEUED.
- C3: recon-all completato e risultati nel viewer; si misurano ore, RAM di picco, disco.
- C5: throughput con 4 pod almeno 3 volte quello con 1; a coda vuota si torna a 0 pod.

Ogni prova scrive la sua variante
e lascia su Girder job e derivati. `Batch.wait()` del client si ferma al primo 5xx: riprendere con
`batch_wait.py`. L'output stampa etichette `sub-`: solo dati pubblici o sintetici.

Annotare i digest delle immagini usate e la dimensione dei
pod (ScaledJob dell'overlay)
(esiti: vedi il paper, Table 1 e materiale supplementare).
