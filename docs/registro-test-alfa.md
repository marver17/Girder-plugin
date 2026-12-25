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
| 2026-12-25 | C1 (MRIQC, tentativi falliti) | a0bd667 (`a0bd667-kc`), worker `mriqc-worker:26.1.1`, manifest v6 | MRIQC sul T1w di `sub-00001` (dataset senza sessioni), lanciato da `researcher1` via API | fallito, poi annullato due volte | 1) job `6b2ea064d866ba807859b94e`: errore dopo 21 s, `--mem-gb 6.3` rifiutato (`KeyError: '3'` in `_to_gb`); 2) `6b2ea0f7d866ba807859b953` (`mem_gb=6`, pod 7Gi): OOMKilled dopo ~4,5 min, rimesso in coda da solo, annullato; 3) `6b2ea39cd866ba807859b954` (`nprocs=1`, pod 8Gi): OOMKilled dopo ~4,5 min, annullato | Difetto del manifest/runner (decimale in `--mem-gb`) e memoria insufficiente per `synthstrip`: `docs/lezioni-worker.md` |
| 2026-12-25 | C1 (MRIQC) | a0bd667 (`a0bd667-kc`) | Stesso lancio con `mem_gb=6`, `nprocs=1`, `timeout=5400`, pod 4 CPU / 11Gi, nodo 15 GB | riuscito, job `6b2ea529d866ba807859b955` | Coda 0,01 s; job 667 s (MRIQC 644 s); CPU 603 s, massimo ~1,0 core; memoria: picco del cgroup 9,7 GiB (cache inclusa), anon massimo campionato 8,4 GiB; cartella di lavoro fino a 462 MB (lettura del cgroup e `du` ogni 15 s, `kubectl exec`); 12 derivati di MRIQC (1 html, 9 svg, `+iqms.json`, `+iqms.parquet`) più config, log, provenienza, `dataset_description.json`, `.bidsignore`: 17 file, 55,8 MB | Percorso `derivatives/mriqc-44136fa3/` (variante = impronta dei parametri), sotto `sub-00001/anat` e `sub-00001/figures`. TemplateFlow incluso nell'immagine è bastato (pod senza Internet) |
| 2026-12-25 | C1 (BIDS) | a0bd667 | Controllo di nomi e layout dei derivati su Girder | conforme per quanto controllato | `derivatives/mriqc-44136fa3/sub-00001/anat/sub-00001_acq-iso08_T1w+iqms.json`, nessun `ses-`; `dataset_description.json` con `DatasetType: derivative`, `GeneratedBy` MRIQC 26.1.1, `DatasetLinks.raw: ../..` | Controllo a vista, senza bids-validator sul derivato. Il nome della cartella porta la variante (non `derivatives/mriqc`). Resta in `logs/` il log del primo tentativo fallito |
| 2026-12-25 | passo 7 (sessioni facoltative: file e bersagli) | 68d21aa (`68d21aa-kc`) | Su ds004199-100 come `researcher1`: `GET session/<sub-00002>/files` e `GET batch/targets` dalla radice del dataset | riuscito | `unit` true, T1w e FLAIR elencati (0,05 s); 100 bersagli con `session_label` null, `warnings` vuoto, 0,27-0,30 s (3 chiamate) | Tempi misurati dal client, via Ingress |
| 2026-12-25 | passo 7 (batch MRIQC) | 68d21aa, `mriqc-worker:26.1.1` | Batch `6b2ec602c6836be8e9a09b53` su `sub-00002` e `sub-00003`, T1w, `mem_gb=6`, `nprocs=1`, pod 4 CPU / 11Gi | parziale: 1 riuscito, 1 annullato dopo 2 OOM | `sub-00002`: job 687 s (MRIQC 665 s), coda 0,02 s; anon massimo campionato 8,5 GiB, cartella di lavoro fino a 458 MB. `sub-00003`: 692 s in coda (un solo worker), `synthstrip` ucciso due volte (anon-rss 10,8 GiB, `dmesg`), annullato al secondo tentativo | Stesse dimensioni del volume (208x320x320, 0,8 mm) per i due soggetti: il margine a 11Gi non basta. Dopo il primo OOM il job è rimasto `running` circa 4,5 min, poi rimesso in coda da solo alla scadenza del lease (300 s) |
| 2026-12-25 | passo 7 (derivati e BIDS) | 68d21aa | Derivati in `derivatives/mriqc-44136fa3/`; download dei soli file di `sub-00002` e bids-validator (immagine `fd296aa-kc`, sorgenti invariati, senza rete) | conforme per quanto controllato | `sub-00002`: 15 file di `sub-00002`, 53,3 MB (report `sub-00002_acq-iso08_T1w.html` alla radice della pipeline, 2 IQM in `anat/`, 9 svg in `figures/`, 3 file in `logs/`); 0 nomi con `ses-` in tutta la cartella; `DatasetType: derivative`. Validatore: 0 errori, 2 avvisi (`README_FILE_MISSING`, `TOO_FEW_AUTHORS`) | Controllo del validatore debole: conta solo 2 file, il resto è in `.bidsignore`. `sub-00003` non ha derivati |
| 2026-12-25 | passo 7 (coorte) | 68d21aa | `GET /bids_hive/cohort` sul dataset, `sub` 00001-00003, `suffix=T1w` | riuscito | 3 righe con `ses` null; `status_mriqc`: `completed` per `sub-00001` e `sub-00002`, `cancelled` per `sub-00003` | |

## Decisioni sul perimetro

| Data | Decisione |
|---|---|
| 2026-12-25 | recon-all solo sul primo soggetto: è un esperimento che ne mostra il funzionamento (C1, C3, C11). Il numero di soggetti si valuta al deploy vero |

## Problemi trovati dalle prove

| Data | ID | Problema | Esito |
|---|---|---|---|
| 2026-12-25 | D3 (preparazione) | ds004199 non ha sessioni: lancio e batch accettavano solo cartelle `ses-` | Supporto alle sessioni facoltative pianificato (piano di girder-architect) |
| 2026-12-25 | D2 | `participants.tsv` di ds004199 inizia con un BOM UTF-8: possibile causa dell'unico `TSV_VALUE_INCORRECT_TYPE` | Da confermare sul rapporto del validatore |
| 2026-12-25 | passo 7 | MRIQC T1w a 0,8 mm può superare 11Gi in `synthstrip` (2 OOM su `sub-00003`, `sub-00002` riuscito) | Rimandato al cluster vero (decisione dell'utente): pod MRIQC a 16Gi (componente mriqc-keda); alzare il limite del pod (serve memoria sul nodo) |
