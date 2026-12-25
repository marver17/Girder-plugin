# Python client (girder_bids)

**You need:** Python 3.10 or later on your PC, a Girder API key (or a token), and the client installed.

`girder_bids` runs on your PC. The computation runs on the workers registered in Girder. The client is built on
`girder_client`. Use `h.gc` for anything it does not cover.

## Install

From the repository root:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install ./girder-bids-client                   # the client and the girder-bids command
pip install './girder-bids-client[mount]'          # optional: read-only mount (adds mfusepy)
```

You should now see `girder-bids --help` print the list of commands.

!!! warning "To verify"
    The install was checked in the client's own virtual environment. Check it on a clean machine before you publish it
    as a supported procedure.

## Credentials

1. Sign in to Girder and open **My account**, then the **API keys** tab. Create a key. Copy the key when it is
   shown. (Labels from the web client; not captured on screen.)
2. Keep the key in an environment variable, never in a script, a notebook or on the command line:

    ```bash
    export GIRDER_API_URL=http://localhost:8080/api/v1      # or your server, with /api/v1
    export GIRDER_API_KEY=<your-api-key>
    ```

What the client reads:

| Where | Python (`connect()`) | Command line (`girder-bids`) |
|---|---|---|
| `GIRDER_API_KEY` | yes | yes |
| `GIRDER_TOKEN` | **no**: `connect()` ignores it | yes |
| Asked on the terminal, if nothing is set | no: it raises an error | yes (the key is typed, not echoed) |

To pass a token from your own code, use `token=`, and get it from your environment or a secret store:

```python
import os, girder_bids

h = girder_bids.connect(token=os.environ["GIRDER_TOKEN"])
```

Do not write the key or the token in a file in the repository.

## Connect and browse

These steps only read data. They were run on the development stack with the synthetic dataset.

```python
import girder_bids

h = girder_bids.connect()                                  # uses GIRDER_API_URL and GIRDER_API_KEY
for d in h.datasets():                                     # the BIDS datasets you can read: name and id
    print(d.doc["name"], d.id)

ds = h.dataset("/collection/<your-collection>/synthetic-bids")   # a Girder path, or a folder id
print(ds.subjects())                                       # [<Subject synthetic-bids/sub-01 ...>, ...]
ses = ds.subject("sub-mni").session("ses-01")              # with or without the sub- and ses- prefixes
print(ses.runs())                                          # the last run of each tool on this session
print(ds.history()[:1])                                    # the latest jobs launched on this dataset
```

`h.dataset(...)` takes a Girder path such as `/collection/<name>/<dataset>`, or a folder id. A plain name such as
`synthetic-bids` raises `NotFound`. Use `h.datasets()` to find the name or the id.

A dataset without sessions (`sub-01/anat/...`) has subjects but no `ses-XX` folders: `ds.units()` lists what a tool
runs on, the sessions and the subjects without sessions (their `label` is `None`). `subject.sessions()` lists only
the `ses-XX` folders of a subject (`Dataset` has no `sessions()`); `subject.units()` gives its sessions, or the subject
itself when it has none.

!!! danger "This loop starts real jobs"
    One job per unit. Print `ds.units()` first and check the list; practise on synthetic data.

```python
for u in ds.units():                 # one Run per unit
    h.mriqc.run(u).wait().download("./out")
```

Folder names need the hyphen: `sub_01` or `ses_01` are not recognised.

## List the tools

```python
print(list(h.tools()))            # the ids of the approved tools
h.mriqc.usage()            # the parameters, as --help does; no job is started
```

On the command line:

```bash
girder-bids tools
girder-bids tools mriqc
```

## Launch, wait, download

Launching starts a real job. Use synthetic data here.

```python
run = h.mriqc.run(ses, modality="T1w")    # one job
run.wait()                                 # raises JobFailed on error or cancel
run.results()["modalities"]["T1w"]         # metrics
run.download("./out")                      # sub-01/ses-01/... and the reports at the root
```

!!! warning "To verify"
    `run`, `wait` and `download` were not executed for this pass, to avoid starting a job. The snippets come from the
    client code. Run them on the development stack before you rely on them.

## Command line

```bash
girder-bids run mriqc /collection/<your-collection>/synthetic-bids/sub-mni/ses-01 --modality T1w --wait
girder-bids job <job-id> --wait --log
girder-bids datasets                       # the datasets you can read: id and name
```

Exit codes: 0 ok, 1 error (job failed, network, permission), 2 wrong use, 3 validation not passed, 130 interrupted.

`girder-bids job <job-id>` without `--wait` exits with 0 even if the job failed or was cancelled. Add `--wait` to get
exit code 1 for a failed job.

## Examples

The repository includes runnable examples: `girder-bids-client/examples/mriqc_session.py` and
`girder-bids-client/examples/freesurfer_session.py`. Run them with the environment variables above, on synthetic data.

## Limits

- Use `https` outside your own machine. With an internal CA, set `REQUESTS_CA_BUNDLE` to the CA file.
- A launch starts one tool job per target. A batch is many jobs.
- The parameters follow the approved manifest. The server builds the final command.

## You should now see

- `h.datasets()` lists the datasets you can read, with their ids.
- `girder-bids tools` lists the approved tools.
