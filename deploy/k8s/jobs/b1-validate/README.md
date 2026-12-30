# Conformità BIDS dei derivati di MRIQC (prove B1 e B2)

Il Job `b1-validate` usa la chiave API del Secret `openneuro-uploader` (come [`client-run`](../client-run/README.md)):

1. `download` (immagine di Girder + `girder_bids`): stampa i `dataset_description.json` (B2), la dimensione, e scarica
   `derivatives/mriqc-c2all` e `derivatives/mriqc-c5b` di ds004199-a2 in un `emptyDir` (16 GiB; si ferma oltre 14 GB);
2. `validate` (immagine `bids-validator-worker`): `bids-validator` v2 in JSON su ogni cartella e riepilogo per codice (B1); stampa anche `toolVersion` dai file di provenienza (in `download`).

Nei log solo id; le etichette `sub-`/`ses-` sono mascherate. Il pod non va sul nodo di MongoDB.

```bash
export KUBECONFIG=<kubeconfig del cluster>
deploy/k8s/jobs/b1-validate/run.sh <ctx>          # --dry-run per il solo controllo lato server
kubectl --context <ctx> -n neurogirder logs -f job/b1-validate -c download
kubectl --context <ctx> -n neurogirder logs -f job/b1-validate -c validate
kubectl --context <ctx> -n neurogirder delete job/b1-validate configmap/b1-validate
```

Per altre varianti: `VARIANTS="c5b" run.sh <ctx>`. `validate` ripete ogni cartella senza `.bidsignore`, per vedere
anche i nomi che il file nasconde al validatore.

**Prerequisiti**: C2 (e C5-B per `c5b`), Deployment `bids-validator-worker`, Secret `openneuro-uploader`, disco sul
nodo per il download. **Esito**: nel log di `validate` errori e avvisi per codice; il Job fallisce se non produce un
rapporto, gli errori trovati si leggono nel log (nessuna soglia automatica). In locale: `python3 download.py
--selftest`, `python3 validate.py --selftest`. Annotare i
digest delle immagini usate (esiti: vedi il paper, Table 1 e materiale supplementare).
