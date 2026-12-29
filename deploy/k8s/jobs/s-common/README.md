# Test di sicurezza S1-S6 (docs/suite-test-alfa.md, L5)

**Usare un'istanza di prova.** S1-S4 cambiano temporaneamente `diadema.workers` (aggiungono il worker finto
`s-probe`) e approvano il manifest del tool finto `secprobe`; alla fine li tolgono. Non modificare i Worker dalla
pagina di amministrazione mentre girano; se un Job viene ucciso a metà, controllare in *Admin → Workers* e
cancellare la collection `SecTest-*`.

| Cartella | Cosa prova |
|---|---|
| `s1-permissions/` | matrice utente x operazione via REST (e il filesystem del mount): l'estraneo non vede nulla |
| `s2-revoke/` | revoca a sessione aperta e con un job in coda: negato alla richiesta successiva |
| `s3-job-token/` | il job token non vale su altri job o cartelle, né dopo fine, annullamento o requeue |
| `s4-worker/` | secret errato, URL http pubblico, nomi con `../` nell'upload |
| [`s5-logs/`](../s5-logs/README.md) | token, segreti, etichette e percorsi nei log dei pod |
| [`s6-images/`](../s6-images/README.md) | scansione Trivy di Harbor e file o variabili segrete nelle immagini |

## Utenti e Secret

Quattro utenti **diversi**, di cui **solo `admin`** amministratore del sito: `admin`, `owner` (lancia), `reader`,
`stranger`. Ognuno crea la sua API key (*My account → API keys*). Se `diadema.launch_users` è impostato, deve
contenere `owner`.

Secret `neurogirder-sectest` nel namespace `neurogirder`:

| Chiave | Valore | Serve a |
|---|---|---|
| `admin-api-key`, `owner-api-key`, `reader-api-key`, `stranger-api-key` | API key dei quattro utenti | S1-S5 |
| `probe-secret` | stringa casuale di almeno 32 caratteri (secret del worker finto) | S1-S5 |
| `harbor-user`, `harbor-token` | robot account di Harbor in sola lettura sul progetto | S6 |

I valori si digitano al prompt: non finiscono in file né nella cronologia della shell (`printf` è interno a bash).

```bash
read -rsp 'admin: ' A; echo; read -rsp 'owner: ' O; echo; read -rsp 'reader: ' R; echo
read -rsp 'stranger: ' S; echo; read -rp 'harbor user: ' HU; read -rsp 'harbor token: ' HT; echo
printf '%s=%s\n' admin-api-key "$A" owner-api-key "$O" reader-api-key "$R" stranger-api-key "$S" \
    probe-secret "$(openssl rand -hex 32)" harbor-user "$HU" harbor-token "$HT" |
  kubectl --context <ctx> -n neurogirder create secret generic neurogirder-sectest --from-env-file=/dev/stdin
unset A O R S HU HT
```

Un robot account di Harbor contiene un `$` nel nome: digitarlo com'è al prompt. Alla fine delle prove cancellare
il Secret e revocare le chiavi.

## Comando (S1-S4)

Prerequisiti: Deployment `girder` installato; BIDS Hive caricato. L'immagine, la CA e `hostAliases` vengono dal
Deployment.

```bash
deploy/k8s/jobs/s1-permissions/run.sh <ctx> --dry-run    # controllo lato server, non crea nulla
deploy/k8s/jobs/s1-permissions/run.sh <ctx>              # idem s2-revoke, s3-job-token, s4-worker
kubectl --context <ctx> -n neurogirder logs -f job/sectest-s1
kubectl --context <ctx> -n neurogirder delete job/sectest-s1 configmap/sectest-s1    # prima di rilanciarlo
```

Una riga JSON per caso (`pass`, `FAIL`, `skipped`) e un riepilogo. Il Job **fallisce** se un caso fallisce, se ne
salta uno (manca una chiave) o se non ne esegue nessuno. In uscita solo nomi dei casi, codici e conteggi.

Crea: i ConfigMap `sectest-s<n>` e `client-run-girder-bids`, la NetworkPolicy del client, il Job; su Girder una
collection privata di dati sintetici, un insieme QC, job `secprobe` e il worker e il manifest di prova. Cancella
alla fine collection, QC, worker e manifest (i job annullati restano nello storico). `python3 sec.py --selftest`
controlla il codice di uscita (serve `girder_client` installato).

I digest delle immagini usate vanno scritti nel registro delle prove (`docs/registro-test-alfa.md`).
