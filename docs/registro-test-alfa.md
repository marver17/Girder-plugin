# Registro dei test dell'alfa (dati per il paper)

Ogni prova della suite (`docs/suite-test-alfa.md`) si annota qui, nell'ordine in cui si esegue, anche se fallisce.
Gli ID (I1, D1, ...) sono quelli della suite. Solo dati pubblici o sintetici; nessun IP, hostname reale, token o
password. Le misure sono quelle viste davvero, con lo strumento usato; le stime si scrivono come tali.

## Ambiente

| Voce | Valore |
|---|---|
| Cluster | minikube (driver docker, containerd), 1 nodo, 6 CPU, 10 GB RAM, Kubernetes v1.37.0 |
| Storage dei dati | file ext4 da 50 GB montato in loop (`/mnt/neurogirder` nel nodo) |
| Manifest | `deploy/k8s/` overlay `minikube` (commit indicato in ogni riga) |
| Accesso | Ingress TLS con CA interna, nomi `*.neurogirder.internal` |
| Dataset A | OpenNeuro ds004199 v1.0.6, CC0: 170 soggetti, nessuna sessione, 773 file, 4,15 GB |

## Prove

| Data | ID | Commit | Cosa | Esito | Misure | Note |
|---|---|---|---|---|---|---|
| 2026-12-25 | prep | 078e8db | Download di ds004199 dal bucket S3 pubblico di OpenNeuro (script con libreria standard, controllo della dimensione di ogni file) | in corso | 773 file, 4,15 GB | Copia locale fuori dal repository |

## Decisioni sul perimetro

| Data | Decisione |
|---|---|
| 2026-12-25 | recon-all solo sul primo soggetto: è un esperimento che ne mostra il funzionamento (C1, C3, C11). Il numero di soggetti si valuta al deploy vero |

## Problemi trovati dalle prove

| Data | ID | Problema | Esito |
|---|---|---|---|
| 2026-12-25 | D3 (preparazione) | ds004199 non ha sessioni: lancio e batch accettavano solo cartelle `ses-` | Supporto alle sessioni facoltative pianificato (piano di girder-architect) |
