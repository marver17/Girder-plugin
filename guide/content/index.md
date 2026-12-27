# NeuroGirder

NeuroGirder is the suite of Girder 5 plugins and workers for neuroimaging data. It stores BIDS datasets,
checks them, runs MRI tools on remote workers, and shows the results.

The suite has these parts:

| Part | What it does | Who uses it |
|---|---|---|
| **BIDS Import** | Uploads a BIDS dataset through a private staging folder, checks it, publishes it | Researcher |
| **BIDS Hive** | Runs MRIQC, FreeSurfer, LST-AI and the BIDS validator on sessions, in batch too | Researcher, admin |
| **NIfTI viewer** | Views NIfTI images and their derivatives in the browser | Researcher |
| **OAuth2** | Sign-in through external identity providers (Keycloak, Google, GitHub, and others) | Admin |
| **Workers** | Containers that run the tools; registered by URL in BIDS Hive | Admin |
| **girder_bids** | Python client and `girder-bids` command, built on `girder_client` | Researcher |

## Who this guide is for

- **Researchers** read the *User* and *Python client* sections.
- **System administrators** read *Install* and *Admin*.
- **Developers** who add a tool read *Developer*.

## How to read a procedure

Each procedure says first what you need (role, permissions, data). It is numbered. At the end it says what you
should see ("You should now see ...").

!!! warning "Synthetic data only"
    The examples use synthetic datasets (`synthetic-bids`, subject `sub-mni`). Do not put patient data, real
    subject labels or identifiers in screenshots, names or notes you share.

## Status

The suite is in beta. BIDS Hive, the workers (`hive-worker`) and the Python client are version `1.0.0b2`. BIDS Import
is `1.0.0b1`, the NIfTI Viewer `1.1.0b2`, OAuth2 Login `1.0.0`. The `NOTICE` file at the root of the repository lists
the third-party software and licenses. The QC review sets are an alpha feature ([QC review](user/qc.md)). Pages marked `To verify` describe behaviour that
has not yet been run end to end on the development stack. See `_coverage.md` in the guide source for the
verification status of each feature.
