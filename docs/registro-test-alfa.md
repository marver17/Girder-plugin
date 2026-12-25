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
| 2026-12-25 | prep | 078e8db | Download di ds004199 dal bucket S3 pubblico di OpenNeuro (script con libreria standard, controllo della dimensione di ogni file) | interrotto | 540/773 file, 2,7 GB in circa 2 h 20 (~0,3 MB/s) | Fermato su un errore DNS temporaneo; per la prova basta una parte (decisione dell'utente). Copia locale fuori dal repository |
| 2026-12-25 | prep | 5f0ed57 | Sottoinsieme ds004199-100: i primi 100 soggetti completi (T1w e FLAIR con JSON), file di primo livello invariati, `participants.tsv` filtrato sulle 100 righe | riuscito | 100 soggetti (55 FCD, 45 controlli), 460 file, 2,3 GB | Unica modifica al dataset: le righe di `participants.tsv` dei soggetti esclusi. I soggetti usano acquisizioni diverse (`acq-iso08`/`acq-sag111` per T1w, `acq-T2sel`/`acq-tse3dvfl` per FLAIR) |
| 2026-12-25 | D1 | fd296aa (immagine `fd296aa-kc`) | Upload di ds004199-100 con `girder-bids upload` come `researcher1` nella collection `OpenNeuro` (staging privato, poi pubblicazione), da host verso Ingress TLS | riuscito | 460/460 file, 2,3 GB in 127 s (~18 MB/s), RSS massimo del client 75 MB, 0 errori di trasferimento; disco del cluster da 2,7 a 5,0 GB | Codice di uscita 3 = dataset pubblicato ma non valido (vedi D2). 55 avvisi di struttura `INVALID_FILENAME` sulle maschere `*_FLAIR_roi.nii.gz`, che non bloccano la pubblicazione |
| 2026-12-25 | D2 | fd296aa | bids-validator lanciato in automatico dopo l'upload, sul worker del cluster | riuscito (il validatore ha girato); dataset NOT VALID | 56 errori: `NOT_INCLUDED` 55 (le maschere `_roi`, nome non BIDS nel dataset originale), `TSV_VALUE_INCORRECT_TYPE` 1; 1722 avvisi (`SIDECAR_KEY_RECOMMENDED` 1318, `GZIP_HEADER_*` 400, altri 4) | Errori del dataset pubblicato, non della piattaforma: da confermare con il validatore sulla copia originale completa. Il rapporto è in `derivatives/bids-validator/reports/` |
| 2026-12-25 | D1 (verifica) | fd296aa | Confronto Girder/copia locale via API come `researcher1` (script in sola lettura) | riuscito | 460/460 file con lo stesso percorso e la stessa dimensione; 20 file a caso riscaricati e identici byte per byte | Girder non salva lo sha512 dei file caricati: confronto completo solo sulle dimensioni, a campione sui contenuti |
| 2026-12-25 | D3 | fd296aa | Indicizzazione bids_import del dataset pubblicato (`POST /bids_import/dataset/:id/index`) e confronto con `participants.tsv` locale | riuscito | 100/100 soggetti, 100 righe, 19/19 colonne con lo stesso nome, conteggi per categoria identici in tutte le colonne; reindicizzazione 0,02 s | Le colonne d'età sono categoriali perché `participants.json` le dichiara con `Levels` (fasce d'età): comportamento corretto. Il `participants.tsv` originale inizia con un BOM UTF-8, che l'indice toglie |

## Decisioni sul perimetro

| Data | Decisione |
|---|---|
| 2026-12-25 | recon-all solo sul primo soggetto: è un esperimento che ne mostra il funzionamento (C1, C3, C11). Il numero di soggetti si valuta al deploy vero |

## Problemi trovati dalle prove

| Data | ID | Problema | Esito |
|---|---|---|---|
| 2026-12-25 | D3 (preparazione) | ds004199 non ha sessioni: lancio e batch accettavano solo cartelle `ses-` | Supporto alle sessioni facoltative pianificato (piano di girder-architect) |
| 2026-12-25 | D2 | `participants.tsv` di ds004199 inizia con un BOM UTF-8: possibile causa dell'unico `TSV_VALUE_INCORRECT_TYPE` | Da confermare sul rapporto del validatore |
