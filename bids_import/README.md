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
gc.authenticate(apiKey="...")
gc.get("bids_import/datasets", parameters={"datasetType": "derivative", "generatedBy": "MRIQC"})
gc.get("bids_import/datasets", parameters={"name": "study", "limit": 50, "offset": 0})
gc.getFolder(folder_id)["bids"]["description"]["Name"]
```

La ricerca restituisce solo i dataset che l'utente può leggere.
