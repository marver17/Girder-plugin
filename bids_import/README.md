# bids_import

Girder 5 plugin to load ready-made BIDS datasets (I1: server only).

1. `POST /bids_import/staging` creates a private staging folder for the user, tied to a destination
   (folder or collection) where the user has WRITE.
2. The user uploads the files into the staging folder with Girder's upload or with girder-client.
3. `GET /bids_import/staging/:id/check` checks the names only (BIDS structure): errors are warnings.
4. `POST /bids_import/staging/:id/promote` groups each `.json` sidecar with its NIfTI, moves the
   folder to the destination with the destination's permissions and runs the NIfTI ingest again.

The sidecar lives in the same item as the NIfTI, as nifti_viewer and the pipelines expect. However, a
folder download from Girder puts the files of an item with several files under the item name
(`anat/sub-01_T1w.nii.gz/sub-01_T1w.json`): for a BIDS layout, rebuild the paths from the file names
(as the workers do), not from the folder download.

## Dataset index (D1)

Every folder that contains a `dataset_description.json` (raw dataset, `derivatives/<pipeline>/`) has the
`bids` field, written only by the server: filtered description (closed set of fields and types, limited texts and
lists), `valid`, `readable`, `isDerivative`, `indexed`. It is updated when the file is uploaded (also by workers)
and on promotion; `POST /bids_import/dataset/:id/index` rebuilds it by hand.

```python
import girder_client
gc = girder_client.GirderClient(apiUrl="https://<girder>/api/v1")
# the key goes in the body, not in the query as authenticate(apiKey=) would do: it stays out of the access logs
gc.setToken(gc.post("api_key/token", data={"key": "..."})["authToken"]["token"])
gc.get("bids_import/datasets", parameters={"datasetType": "derivative", "generatedBy": "MRIQC"})
gc.get("bids_import/datasets", parameters={"name": "study", "limit": 50, "offset": 0})
gc.getFolder(folder_id)["bids"]["description"]["Name"]
```

The search returns only the datasets that the user can read. Each dataset has a `summary` computed on what
the user can read (`subjects`, `sessions`, `datatypes`, `sizeBytes`, `validation`; `summary=false` to
omit it); `sizeBytes` and `datatypes` are like the BIDS Hive matrix (root files and `sub-*`
folders, without derivatives, sourcedata, code); for derivatives only `subjects` (from participants.tsv) and
`validation`.

### participants.tsv (D5): aggregates only

`bids.participants` contains the number of participants and, per column, aggregates only: counts per
value for categorical columns, missing values (`n/a`) in `missing`, median and rounded quartiles for numbers (with
at least 10 values, never minimum and maximum), only the number of values for IDs, free text and codes (columns
with a different value per person, with more than 20 values or with an identifier-like name, unless `Levels` are
declared in `participants.json`); labels and descriptions from `participants.json`. The rows stay only in the file
(max 1 MB for the index).

The counts are exact: small-cell suppression (`K` in `participants.py`) is off
(`K = 1`), because today whoever reads the index has READ on the dataset and can already download the file. Raise it
to 5 before exposing the index to people without access to the dataset (e.g. an open catalogue): values under the
threshold are summed into `other` without naming them, and `missing` is shown only next to visible counts. Filters:
`minParticipants`, `hasColumn`.

```python
gc.get("bids_import/datasets", parameters={"minParticipants": 50, "hasColumn": "group"})
```
