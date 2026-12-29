# S5: segreti e identificativi nei log dei pod

Conta, nei log di tutti i pod presenti nel namespace (e della corsa precedente dei container riavviati), token,
segreti noti, etichette `sub-`/`ses-`, percorsi e nomi di tag DICOM. Stampa solo nomi di pod/container e conteggi,
mai righe o valori.

**Prerequisiti**: Secret `neurogirder-sectest` ([S1-S6](../s-common/README.md)); permesso di creare ServiceAccount,
Role e RoleBinding nel namespace. Lanciarlo dopo le prove, con i pod ancora esistenti.

```bash
deploy/k8s/jobs/s5-logs/run.sh <ctx>              # --dry-run per il solo controllo lato server
kubectl --context <ctx> -n neurogirder logs -f job/sectest-s5
deploy/k8s/jobs/s5-logs/run.sh <ctx> --cleanup    # sempre, a prova finita
```

**Cosa crea**: ConfigMap, Job e ServiceAccount `sectest-s5`; un Role che legge `pods` (get, list) e `pods/log` (get)
del namespace, con il suo RoleBinding; una NetworkPolicy che apre l'uscita sulle porte 443, 6443 e 8443 (senza
destinazione: serve per l'API server). `--cleanup` cancella tutto.

**Segreti letti**: per cercarli nei log, il pod riceve le API key e `probe-secret` di `neurogirder-sectest` e, dal
Secret `neurogirder`, `BIDS_VALIDATOR_WORKER_SECRET`, `DIADEMA_WORKER_SECRET`, `FREESURFER_WORKER_SECRET` e
`LSTAI_WORKER_SECRET`. I secret dei worker registrati a mano non si cercano.

**Esito**: il Job fallisce se trova token o segreti (`FAIL`) o se non legge nessun log. Le righe `review`
(etichette, percorsi, tag) si attribuiscono a mano. `python3 s5.py --selftest` in locale.

I digest delle immagini usate vanno scritti nel registro delle prove (`docs/registro-test-alfa.md`).
