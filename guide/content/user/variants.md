# Variants

**You need:** a launch that uses a variant name, or an existing result you want to keep.

A variant is a separate derived dataset for one configuration of a tool. It writes to its own folder,
`derivatives/<tool>-<variant>/`, so the results of different settings never overwrite each other.

## Name a variant

```python
run = h.freesurfer.recon_all(ses, variant="t3", three_t=True)   # derivatives/freesurfer-t3/
```

On the command line, add `--variant t3` to `girder-bids run` (the tool parameters follow the target; see
`girder-bids tools <tool>` for their names).

Without `variant`:

- **default parameters** (nothing changed): the results go to `derivatives/<tool>/`, as with the tool's command line;
- **changed parameters**: the name is a fingerprint of the parameters that change the command, and the folder is
  `derivatives/<tool>-<fingerprint>/`. Two launches with the same parameters go to the same folder.

A default run uses `derivatives/<tool>/` only if that folder does not exist yet, or already holds default runs with
the same parameters. Otherwise it goes to `derivatives/<tool>-<fingerprint>/`:

- the default parameters of the tool changed since `derivatives/<tool>/` was created;
- `derivatives/<tool>/` was not created by BIDS Hive (for example you uploaded the output of the command line);
- the dataset already has the fingerprint folder of the current defaults, and no `derivatives/<tool>/`.

When the destination is not `derivatives/<tool>/`, the confirmation window says why, under **Destination**.

Empty `derivatives/<tool>-<fingerprint>/` folders left by earlier versions are removed the next time a job of the
same dataset fails or is cancelled. A folder with any item or subfolder is never touched.

The launch confirmation and the launch result tell you the destination.

A variant also keeps one tool version: after a tool upgrade, launch with a new variant name.

!!! note "Sessions completed before variants existed"
    A batch does not repeat them, unless you turn off *skip completed*; a single launch asks you to confirm.

## Replace a result

If the variant already has results for the session, the launch stops with `ResultsExist`
(the server message says *Results already exist in derivatives/...*). Two ways forward:

- use a new variant name, or
- use `replace=True` (Python) or `--replace` (command line) to overwrite the results of that variant.

```python
h.freesurfer.recon_all(ses, variant="t3", replace=True)
```

!!! danger "Replace overwrites"
    `replace=True` overwrites the existing results of that variant for the session. Download what you need first
    ([Results and derivatives](results.md)).

## Download one variant

```python
ds.download_derivatives("freesurfer", "./out", variant="t3")   # variant is required when several exist
```

## You should now see

- A new folder `derivatives/<tool>-<variant>/` in the dataset, next to the other variants.

!!! warning "To verify"
    No variant was launched for this pass, so the folder names were not seen on the stack. The behaviour comes from the
    client and the server code.
