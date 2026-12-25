# Results and derivatives

**You need:** a finished job (status *completed*) and read access to the dataset.

Results go to `derivatives/<tool>-<variant>/` in the nearest BIDS dataset above the session (the folder with
`dataset_description.json`). New derivatives have `SourceDatasets` in their `dataset_description.json`. Without a variant name, the folder is
`derivatives/<tool>-<fingerprint>/` ([Variants](variants.md)). Each derivative keeps its provenance: which job and which
parameters made it.

## See the log in the web client

Open the session folder or the item. The **Logs** command is at the top of the **BIDS Hive** panel, under its title.
Click it and choose the tool. The last run of each tool is listed with its date, state, short job id, its `.log` file in
`derivatives/<tool>-<variant>/logs/` and a **Job log** link. When the results shown come from an earlier run, a
"Results shown here: run of ..." line lists that run too. The job log and the link are shown to the owner of the job and
to admins.

![The BIDS Hive panel of a session: Logs at the top, then the tools](../img/user-launch-form.jpg)

## Download (Python)

```python
run.download("./out")                       # one session: sub-01/ses-01/... and the reports at the root
ds.download_derivatives("mriqc", "./out")   # the whole derivative folder of the dataset
run.results()["modalities"]["T1w"]          # metrics, for MRIQC
```

## Download (command line)

```bash
girder-bids download-derivatives /collection/<your-collection>/synthetic-bids mriqc ./out
```

## Mount read-only

To open the data as if it were on disk (for example in ITK-SNAP), mount the dataset read-only. This needs the `mount` extra:

```bash
pip install './girder-bids-client[mount]'
girder-bids mount /collection/<your-collection>/synthetic-bids ~/synthetic-bids
girder-bids umount ~/synthetic-bids
```

The mount is read-only. The mount point must be an empty folder. Mounted data are patient data in real projects: keep the
mount private.

!!! warning "To verify"
    The mount was not run for this pass. The commands come from `girder-bids mount --help`.

!!! warning "Derivatives are never written outside the dataset"
    Old results written under `<collection>/derivatives` are not found by QC review any more. Move them into the dataset
    folder (the one with `dataset_description.json`) by hand.

## You should now see

- The downloaded folder with the derivative tree, and the reports at its root.
