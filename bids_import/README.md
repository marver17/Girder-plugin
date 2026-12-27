# bids_import

Plugin Girder 5 per caricare dataset BIDS già pronti (I1: solo server).

1. `POST /bids_import/staging` crea una cartella di staging privata dell'utente, legata a una destinazione
   (cartella o collection) su cui l'utente ha WRITE.
2. L'utente carica i file nella cartella di staging con l'upload di Girder o con girder-client.
3. `GET /bids_import/staging/:id/check` controlla i soli nomi (struttura BIDS): gli errori sono avvisi.
4. `POST /bids_import/staging/:id/promote` raggruppa ogni sidecar `.json` con il suo NIfTI, sposta la
   cartella nella destinazione con i permessi della destinazione e rilancia l'ingest dei NIfTI.

Il sidecar sta nello stesso item del NIfTI, come si aspettano nifti_viewer e le pipeline. Il download
di una cartella da Girder mette però i file di un item con più file sotto il nome dell'item
(`anat/sub-01_T1w.nii.gz/sub-01_T1w.json`): per un layout BIDS si ricostruiscono i percorsi dai nomi
dei file (come fanno i worker), non dal download della cartella.

## Indice dei dataset (D1)

Ogni cartella che contiene un `dataset_description.json` (dataset raw, `derivatives/<pipeline>/`) ha il
campo `bids`, scritto solo dal server: descrizione filtrata (campi e tipi chiusi, testi e liste limitati),
`valid`, `readable`, `isDerivative`, `indexed`. Si aggiorna quando il file viene caricato (anche dai worker)
e alla promozione; `POST /bids_import/dataset/:id/index` lo rifà a mano.

```python
import girder_client
gc = girder_client.GirderClient(apiUrl="https://<girder>/api/v1")
# la chiave nel corpo, non nella query come farebbe authenticate(apiKey=): non finisce nei log di accesso
gc.setToken(gc.post("api_key/token", data={"key": "..."})["authToken"]["token"])
gc.get("bids_import/datasets", parameters={"datasetType": "derivative", "generatedBy": "MRIQC"})
gc.get("bids_import/datasets", parameters={"name": "study", "limit": 50, "offset": 0})
gc.getFolder(folder_id)["bids"]["description"]["Name"]
```

La ricerca restituisce solo i dataset che l'utente può leggere. Ogni dataset porta un `summary` calcolato su ciò
che l'utente può leggere (`subjects`, `sessions`, `datatypes`, `sizeBytes`, `validation`; `summary=false` per
ometterlo); `sizeBytes` e `datatypes` come la matrice di BIDS Hive (file della radice e cartelle
`sub-*`, senza derivatives, sourcedata, code); per i derivati solo `subjects` (da participants.tsv) e `validation`.

### participants.tsv (D5): solo aggregati

`bids.participants` contiene il numero di partecipanti e, per colonna, solo aggregati: conteggi per
valore delle categoriche, mancanti (`n/a`) in `missing`, mediana e quartili arrotondati per i numeri (con
almeno 10 valori, mai minimo e massimo), il solo numero di valori per ID, testo libero e codici (colonne con un valore diverso per persona, con
oltre 20 valori o con nome da identificativo, salvo `Levels` dichiarati in `participants.json`);
etichette e descrizioni da `participants.json`. Le righe restano solo nel file (max 1 MB per l'indice).

I conteggi sono esatti: la soppressione delle celle piccole (`K` in `participants.py`) è disattivata
(`K = 1`), perché oggi chi legge l'indice ha READ sul dataset e può già scaricare il file. Va portata a 5
prima di esporre l'indice a chi non ha accesso al dataset (es. un catalogo aperto): valori sotto soglia
sommati in `other` senza nominarli, `missing` solo accanto a conteggi visibili. Filtri: `minParticipants`,
`hasColumn`.

```python
gc.get("bids_import/datasets", parameters={"minParticipants": 50, "hasColumn": "group"})
```
