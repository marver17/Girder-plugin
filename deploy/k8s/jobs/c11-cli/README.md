# C11: equivalenza di MRIQC fra piattaforma e riga di comando

Primi 10 soggetti di ds004199, T1w. `run.sh` lancia il Job `c11-cli` (20 pod: due corse indipendenti per soggetto,
`mriqc-worker` per digest, comando del manifest `mriqc` v6 con i parametri di C2, config B, nodi worker 1-3); ogni pod
stampa gli IQM della corsa e quelli della piattaforma (`derivatives/mriqc-c2all`, letti dal parquet). Serve il Secret
`openneuro-uploader` (usato solo dall'initContainer).

```bash
export KUBECONFIG=<kubeconfig del cluster>
deploy/k8s/jobs/c11-cli/run.sh <ctx>            # --dry-run per il solo controllo lato server
kubectl --context <ctx> -n neurogirder get pods -l c11=cli
mkdir -p "$OUT" && for p in $(kubectl --context <ctx> -n neurogirder get pods -l c11=cli -o name); do
  kubectl --context <ctx> -n neurogirder logs "$p" -c mriqc > "$OUT/${p#pod/}.log"; done
python3 deploy/k8s/jobs/c11-cli/compare.py "$OUT"   # --selftest senza argomenti
kubectl --context <ctx> -n neurogirder delete job/c11-cli configmap/c11-cli
```

`c11_girder.py` senza `SUBJECT`, lanciato con `../client-run/run.sh <ctx> c11_girder.py`, scarica configurazione, log,
provenienza e tempi dei job della piattaforma (Job `client-c11-girder`).
