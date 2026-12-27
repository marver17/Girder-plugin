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

1. Sign in to Girder and open **My account**, then the **API keys** tab. Click **Create new key**. Copy the key
   when it is shown.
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

### Read-only key

For a key that can only read, create it with these scopes:

- **Read data** (`core.data.read`)
- **Read your user information** (`core.user_info.read`)

With this key the client reads tools, history, results, batch status, the cohort and QC, and downloads derivatives. It
cannot launch, cancel or upload.

To read the logs of a job, or to reattach to a job by id (`girder-bids job <id>`, `Run.log()`), also add:

- **List and read jobs** (`jobs.rest.list_job`)

This scope also lists your own jobs and their logs. The logs can contain `sub-` and `ses-` labels.

!!! note "Checked on 2026-12-26"
    The scope labels are the ones Girder lists (`TokenScope.listScopes()`). The server side is covered by tests (two
    scopes read the plugin and are refused on launches and on `GET job/:id`; the third scope opens it); the client
    was not run end to end with a read-only key.

## Connect and browse

These steps only read data. They were run on the development stack with the synthetic dataset.

```python
import girder_bids

h = girder_bids.connect()                                  # uses GIRDER_API_URL and GIRDER_API_KEY
for d in h.datasets():                                     # the BIDS datasets you can read: name and id
    print(d.name, d.id)

ds = h.dataset("/collection/<your-collection>/synthetic-bids")   # a Girder path, or a folder id
print(ds.subjects())                                       # [<Subject synthetic-bids/sub-01 ...>, ...]
ses = ds.subject("sub-mni").session("ses-01")              # with or without the sub- and ses- prefixes
print(ses.runs())                                          # the last run of each tool on this session
print(ds.history()[:1])                                    # the latest jobs launched on this dataset
```

`h.dataset(...)` takes a Girder path such as `/collection/<name>/<dataset>`, or a folder id. A plain name such as
`synthetic-bids` raises `NotFound`. Use `h.datasets()` to find the name or the id.

`h.datasets()` lists the datasets you can read. It leaves out the derivative folders
(`derivatives/<tool>/`, `derivatives/<tool>-<variant>/`); `h.datasets(datasetType="derivative")` lists them.
Run tools on the raw dataset only.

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

Tools that belong to a suite are also grouped under the suite name. `girder-bids tools` lists them under the suite
title, and in Python:

```python
h.<suite>                                   # lists the commands of the suite
h.<suite>.<Command>.run(session).wait()
getattr(h.<suite>, "3dSkullStrip")          # a name that is not a Python identifier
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

## Waiting, errors and retries

`run.wait()`, `batch.wait()` and `status()` retry when Girder is briefly unavailable (HTTP 500, 502, 503, 504,
connection errors, read timeouts). The waits grow (5, 10, 20, 40, then 60 s), with a warning for each retry. 4xx errors
and SSL certificate errors are raised at once. Launch, cancel and download are never retried.

```python
run.wait(retry_for=900)      # default: give up after 900 s of consecutive errors; 0 disables retries
run.wait(timeout=3600)       # the timeout also applies while retrying
```

After the budget the client raises `girder_bids.GirderUnavailable`. The job keeps running on the server.

When the `timeout` of `wait()` expires, `WaitTimeout` says if the job *keeps running on the server* or *is still queued
on the server: no worker has taken it yet* (followed by the reason when you may see it). `run.queue_reason()` returns
that reason.

!!! warning "To verify"
    This section was written from the client code and tests; it was not run against the stack.

## Command line

```bash
girder-bids run mriqc /collection/<your-collection>/synthetic-bids/sub-mni/ses-01 --modality T1w --wait
girder-bids job <job-id>                   # status once; a queued job also says why
girder-bids job <job-id> --wait --log
girder-bids datasets                       # the datasets you can read: id and name
girder-bids run mriqc /collection/<your-collection>/synthetic-bids   # a batch: one line per session, with its job id
girder-bids job <batch-id>                 # status of every job of the batch
girder-bids cancel <job-id or batch-id>
```

`run` on a subject or a dataset and `job <batch-id>` print the subject and session of each job. Add `--mask` to hide
the labels, for example before you paste the output in a ticket. A batch has no log: use the id of one of its jobs.
`girder-bids download-derivatives` exits with 1 when there is no result to download.
`girder-bids tools <tool>` shows the command-line options of the tool.

Exit codes: 0 ok, 1 error (job failed, network, permission), 2 wrong use, 3 validation not passed, 130 interrupted.

`girder-bids job <job-id>` without `--wait` reads the status once, without retries, and exits with 0 even if the job
failed or was cancelled. Add `--wait` to get exit code 1 for a failed job. With `--json`, the reason of a queued job
is in the field `message`. Error messages of the command line name CLI options (`--force`, `--replace`,
`girder-bids job <id>`), not Python calls.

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
