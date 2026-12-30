# S6: immagini in uso

Per le immagini di Harbor usate da Deployment, StatefulSet, pod e ScaledJob: (1) interroga Harbor in sola lettura
(scansione Trivy se già presente, CVE critiche, variabili con nome da segreto in ENV e cronologia di build); (2) con
un Job per immagine, cerca dentro il contenitore file che somigliano a segreti (`scan.sh`, senza rete né
credenziali).

**Prerequisiti**: chiavi `harbor-user`/`harbor-token` (robot di sola lettura) nel Secret `neurogirder-sectest`
([S1-S6](../s-common/README.md)); KEDA installato. I Job di scansione scaricano sui nodi le immagini grandi che non
hanno già: `SCAN=0` esegue la sola parte Harbor.

```bash
deploy/k8s/jobs/s6-images/run.sh <ctx>                  # --dry-run; SCAN=0 per la sola parte Harbor
kubectl --context <ctx> -n neurogirder logs job/sectest-s6
kubectl --context <ctx> -n neurogirder get jobs | grep sectest-s6    # attendere la fine delle scansioni
kubectl --context <ctx> -n neurogirder logs job/sectest-s6-scan-1    # una per immagine
# pulizia
kubectl --context <ctx> -n neurogirder delete configmap/sectest-s6 \
  $(kubectl --context <ctx> -n neurogirder get jobs -o name | grep sectest-s6)
```

**Esito**: il Job `sectest-s6` fallisce senza credenziali, senza immagini o se Harbor non risponde per una di
esse; `review` va guardato a mano. Un Job `sectest-s6-scan-*` fallisce se la scansione non è riuscita (i soli
errori tollerati sono i "Permission denied": non root, i file leggibili solo da root non si esaminano; un'immagine
senza `sh` fallisce). I file trovati non cambiano l'esito: vanno letti nel log. In locale:
`python3 s6.py --selftest`, `sh scan.sh --selftest`.

**Crea**: ConfigMap `sectest-s6`, NetworkPolicy del client, Job `sectest-s6` e `sectest-s6-scan-<n>` (nell'ordine
stampato da `run.sh`).

Annotare i digest delle immagini esaminate
(esiti: vedi il paper, Table 1 e materiale supplementare).
