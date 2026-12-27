# Upload and validate a dataset

**You need:** write access to the collection or folder where the dataset goes, and a local BIDS dataset folder with a
`dataset_description.json` at its root. Use **synthetic or de-identified** data only. If you do not have a dataset, create
the synthetic one in [Create a synthetic dataset](#create-a-synthetic-dataset).

!!! warning "Put each dataset in its own folder"
    Tools write their results to the dataset folder above the session (the folder with `dataset_description.json`). A
    dataset imported directly into a collection, with `sub-*` folders right below it, has no such folder for the tools:
    upload it into a folder, or move it there, before you launch a tool.

The upload goes to a private staging folder first. The dataset appears in the destination only when you publish it.
Structure problems are warnings: they do not stop the publication.

## Steps (web)

1. Open the collection or folder where the dataset must go.
2. Start the upload with the **Upload BIDS dataset** action: the green BIDS button, or the folder actions menu.
3. In the dialog **Upload a BIDS dataset into ...**, click **Choose the dataset folder…** and select the folder on your
   computer.
4. Check **Dataset name at the destination**. Do not use patient data in the name.
5. Click **Upload**. When it finishes, read the structure warnings. Typical codes:

    | Code | Meaning |
    |---|---|
    | `UNEXPECTED_TOP_LEVEL_FILE` | A file sits at the top level, where BIDS allows only a few names (`README`, `CHANGES`, `*.json`, `*.tsv`, ...) |
    | `UNEXPECTED_TOP_LEVEL_FOLDER` | A folder at the top level that BIDS does not define |
    | `INVALID_SESSION_FOLDER` | A `ses-` folder name has characters that are not letters or digits |
    | `INVALID_DATATYPE_FOLDER` | A folder under a subject is not a BIDS data type (`anat`, `func`, `dwi`, `fmap`, ...) |
    | `INVALID_FILENAME` | A file name does not follow the BIDS pattern |
    | `NAME_DOES_NOT_MATCH_FOLDERS` | The `sub-` or `ses-` label in the file name differs from its folders |
    | `UNEXPECTED_FILE` | A file where BIDS does not expect one |
    | `CORRUPT_GZIP` | A `.nii.gz` file is truncated or corrupt (not checked under `derivatives/`, `sourcedata/`, `code/`); upload it again |
    | `UNREADABLE_FILE` | A `.nii.gz` file could not be read from the server storage; upload it again or ask the administrator |
    | `MISSING_DATASET_DESCRIPTION`, `INVALID_DATASET_DESCRIPTION` | `dataset_description.json` is missing, unreadable or lacks `Name` or `BIDSVersion` |

6. If the validator worker is approved, click **Validate** to run the full check on the staging copy.
7. Click **Publish dataset**. The dataset appears in the destination.
8. Open the dataset. Its card says *Not validated yet* if no check ran. Click **Validate** to run the full check, or
   **Validate again** after a fix.

!!! note "Publishing does not validate"
    From the web, publishing does not start the validator. The Python and command-line uploads do validate by default.

!!! warning "To verify"
    The dialog labels were read from the web client code. The dialog was not captured on screen for this pass, and no
    dataset was uploaded. Confirm the button order on the development stack, with a synthetic dataset.

## Steps (Python)

```python
import girder_bids

h = girder_bids.connect()                                       # GIRDER_API_KEY from the environment
ds = h.upload("./synthetic-bids", "/collection/<your-collection>")   # name="..." to change the folder name
print([w["code"] for w in ds.warnings])                         # structure warnings; they do not block
print(ds.validation.wait().results()["valid"])                  # True or False
```

Use `validate=False` in `h.upload(...)` to skip the validation.

## Steps (command line)

```bash
girder-bids upload ./synthetic-bids /collection/<your-collection> --name synthetic-bids
girder-bids validate /collection/<your-collection>/synthetic-bids --wait
```

- `--no-validate` skips the validation of the upload.
- Exit code 0: done. Exit code 3: the validation did not pass. The dataset is still published.

## If the upload stops

Run the same command again. Files that already arrived are skipped, and the interrupted file starts again.

If the staging folder holds files that are not in your local folder, the command stops with a `Conflict` and changes
nothing. Use `--prune` only if you are sure the staging copies are not the only copy.

## Upload the same dataset again

The name must be free at the destination. If a folder or item with that name already exists there, the upload stops
before it copies anything, with HTTP 409 and the message *The destination already contains <name>.* This includes a
dataset you published earlier. To upload again:

1. Use another **Dataset name at the destination** (web), or `--name` (command line, or `name=` in Python), or
2. Delete the old dataset from the destination first, if you do not need it.

!!! warning "To verify"
    The message comes from the server code (`createStaging`). It was not triggered on the stack, because it needs an
    upload that succeeded first. Check how the web dialog shows it.

## Create a synthetic dataset

The repository has no generator for BIDS datasets. The script below writes a minimal one: one subject, one session and
one T1w image full of zeros. It uses only the standard library, and it has no patient data. Save it outside the
repository, for example as `make_synthetic_bids.py`:

```python
import gzip, json, struct, sys
from pathlib import Path

def nifti_zeros(shape=(8, 8, 8)):
    """NIfTI-1 file of zeros (uint8): 348-byte header, 4 bytes of extension flag, then the data."""
    hdr = bytearray(352)
    struct.pack_into("<i", hdr, 0, 348)                         # sizeof_hdr
    struct.pack_into("<8h", hdr, 40, 3, *shape, 1, 1, 1, 1)     # dim
    struct.pack_into("<h", hdr, 70, 2)                          # datatype: uint8
    struct.pack_into("<h", hdr, 72, 8)                          # bitpix
    struct.pack_into("<8f", hdr, 76, 1, 1, 1, 1, 1, 0, 0, 0)    # pixdim
    struct.pack_into("<f", hdr, 108, 352.0)                     # vox_offset
    hdr[344:348] = b"n+1\0"                                     # magic
    return bytes(hdr) + bytes(shape[0] * shape[1] * shape[2])

root = Path(sys.argv[1])
anat = root / "sub-01" / "ses-01" / "anat"
anat.mkdir(parents=True, exist_ok=True)
(root / "dataset_description.json").write_text(
    json.dumps({"Name": "synthetic-bids", "BIDSVersion": "1.9.0", "DatasetType": "raw"}, indent=2))
(anat / "sub-01_ses-01_T1w.json").write_text(json.dumps({"RepetitionTime": 2.0}, indent=2))
with gzip.open(anat / "sub-01_ses-01_T1w.nii.gz", "wb") as f:
    f.write(nifti_zeros())
print("created", root)
```

Run it, then upload the folder:

```bash
python3 make_synthetic_bids.py ./synthetic-bids
```

The result has these files: `dataset_description.json`, `sub-01/ses-01/anat/sub-01_ses-01_T1w.json` and
`sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz`. It passes the structure checks with no warnings. The generator was
tested on the development stack, with the server-side structure check and a NIfTI reader.

To remove it later, delete the local folder with `rm -r ./synthetic-bids`. Delete the uploaded dataset from Girder in
the web client (it is a folder you own).

## You should now see

- The dataset in the destination folder, with its sessions. The BIDS Hive panel appears on each session folder unless an
  admin has hidden it ([Users and access](../admin/users-access.md)).
- A validation result on the dataset card, after you run **Validate**.
