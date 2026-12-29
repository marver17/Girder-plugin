# Follow a job and read an error

**You need:** the job ID (shown after a launch), or the **My jobs** page.

## Follow a job

1. In the web client, click your name (user menu, top right), then **My jobs**.
    In the new app (not released yet) admins also have the list of all jobs, with a **Launched by** column that only
    admins see.
2. Use the **Type** and **Status** filters to narrow the list. Status has *Success*, *Error* and *Canceled*. **Type**
   shows internal job names: `diadema_mriqc` (and `diadema_freesurfer`, `diadema_lstai`) for the BIDS Hive tools,
   `bids_hive.<tool>` for tools added later, `celery` for Girder's own jobs.
3. Click a job title. The job detail page shows its status, timeline, log output and parameters.
- In Python: `run = h.job("<job-id>")`, then `run.wait(verbose=True)` to print progress and new log lines.
- On the command line: `girder-bids job <job-id> --wait`.

`wait()` raises `JobFailed` when the job ends in error or is cancelled. The command line returns exit code 1 in that case.
Without `--wait`, `girder-bids job <job-id>` only prints the status and exits with 0, even if the job failed or was
cancelled.

## Queued or running

The web client keeps the two states apart:

- **Session panel:** the run button reads **Queued…** until a worker takes the job, then **Running…**. When the server
  knows why the job waits, the reason is written under the button. Only the person who launched the job and admins see
  the reason.
- **Dataset page, batch panel:** queued jobs are counted apart, for example
  *MRI QC 1 completed · 0 running · 2 queued · 1 to do (of 4)*. The *queued* count shows only when it is not zero.
- **Batch table:** a queued row shows the reason in its progress column.
- **Command line:** `girder-bids job <job-id>` prints `job <job-id> mriqc: queued (<reason>)`. With `--json` the
  reason is in the field `message`.
- **Python:** `run.queue_reason()` returns the reason. The `wait()` timeout message includes it.

A job that goes back to the queue because its worker stopped or was revoked shows that cause, for example
`Worker terminated: job released.` or `Worker revoked by an administrator.`. When a job is cancelled or fails, its progress notice
(for example *MRIQC running*) closes.

!!! warning "To verify"
    **Queued…**, the reason under the button and in the batch table were read from the code, not seen on screen. The
    batch panel line without queued jobs was read on the stack.

## Read the log

- Web: open the session folder or the item and click **Logs** at the top of the **BIDS Hive** panel. The list opens at once
  with the last run of each tool: its date, state, job id, its `.log` file and a **Job log** link (for the owner of the
  job and for admins). If the panel is closed, click its title first.
- Python: `print(run.log(tail=50))`
- Command line: `girder-bids job <job-id> --log --tail 50`

The output of a tool starts with the command that the worker ran, for example
`Command: mriqc '{input_dir}' '{output_dir}' participant --participant-label '***' ...`. Flags and option values are
shown as used. The subject and session labels are hidden (`***`), and the working folders of the worker appear as
`{input_dir}`, `{output_dir}` and `{work_dir}`. The `.log` file among the derivatives has the same line. Only this line
is masked: the output of the tool below it can show labels and paths.

!!! warning "Patient labels in logs"
    Logs and `history` show subject and session labels without masking. Check before you paste them in a ticket.

## Status

The job status (**My jobs**, job detail page) is one of *Success*, *Error* or *Canceled*. The session panel shows the state
of each tool, with the values below.

| State | Meaning | What to do |
|---|---|---|
| queued | No worker has taken the job yet | Read the reason ([My job stays queued](../troubleshooting.md#my-job-stays-queued)) |
| running | Executing on the worker | Wait |
| completed (job: *Success*) | Finished, results written | Open the results |
| error (job: *Error*) | The tool or the worker failed | Read the log tail, then the cause below |
| cancelling, cancelled (job: *Canceled*) | Stopped by you or an admin. You can cancel your own job even with read-only access to the session; reset needs write access | Launch again if needed |

!!! warning "To verify"
    *Queued* and *Running* as job labels on **My jobs** were not seen on the stack for this pass. *Success*, *Error* and
    *Canceled* were.

## Common causes

| Message | Likely cause |
|---|---|
| `Assetstore is unavailable or has insufficient free space` | The assetstore disk is below the reserve (10 GiB by default). See [Testing and full deployments](../install/deployments.md) |
| Worker unreachable, `Unreachable (ConnectionError)` in the admin page | The worker is not running, or its URL is wrong. See [Workers](../admin/workers.md) |
| Job stays *queued* | See [My job stays queued](../troubleshooting.md#my-job-stays-queued) |
| `Out of memory: limit X GiB, peak Y GiB` | The tool needed more memory than the worker container has. The job is not run again. Ask the admin to raise the limit, or lower `nprocs` (MRIQC), then launch again |
| `Out of memory (worker killed, probably for lack of memory): limit X GiB` | The whole worker was killed; the restarted worker reported it. Same remedy. The job is not run again |
| `Worker lost, attempt N of 3` | The worker stopped answering for 5 minutes. The job goes back to the queue; after the third attempt it ends in error. Ask the admin to check the worker |
| Manifest not approved | An admin must Approve the manifest |
| `ResultsExist` on launch | The variant already has results. See [Variants](variants.md) |
| `This session is not inside a BIDS dataset: ...` (400) | No folder above the session has a `dataset_description.json`. Move the subjects into a dataset folder. See [Launch a tool](launch-tool.md) |
| `Tools cannot run on a derivative dataset yet (...)` (400) | The session is inside `derivatives/<pipeline>/` or a derivative dataset. Launch on the raw BIDS dataset |
| `No sub-XX folder above the session: launch this session alone with participantLabel, or put it inside a sub-XX folder` (400) | The session is not inside a `sub-XX` folder. Launch it alone with the participant label in the advanced options, or move it into a `sub-XX` folder |
| `Subject sub-XX mixes session folders (ses-*) and data folders (anat/, func/, ...). Move the data folders into a ses-* folder` (400) | A subject with `ses-*` folders also has data folders next to them. Move those data folders into a `ses-*` folder |
| `Subject sub-XX has sessions: run the tool on a session (ses-*)` (400) | You launched on a subject that has sessions. Open the `ses-*` folder, or run a batch from the dataset |
| `Subject sub-XX is inside derivatives/, sourcedata/ or code/: it is not raw data` (400) | The subject folder is not raw data. Launch on the subject in the raw dataset |
| `Subject sub-XX has no data folders (anat/, func/, ...) and no sessions` (400) | The subject folder has no datatype folder (`anat/`, `func/`, ...). Check the import |
| `The folder is not a BIDS subject or session (sub-*, ses-*)` (400) | The launch was not on a `sub-XX` or `ses-XX` folder. Open the subject or session folder |
| `participantLabel does not match the subject folder sub-XX` (400) | The participant label in the advanced options differs from the subject folder. Clear it, or set it to `XX` |
| Yellow warning `sub-XX: anat/ is outside the ses-* folders and is not processed` (batch panel and batch window) | Not an error: the sessions of that subject still run, and the data folders listed are left out. Move them into a `ses-*` folder to include them |
| `No write permission on the derivatives folder` or `No write permission on the derivatives root` (403) | You cannot write in `derivatives/<pipeline>/` (dataset-level tools such as MRIQC group) or in `derivatives/` (session launch). Ask the dataset owner |
| `The owner has no WRITE permission on the destination folder` (403, in the job log) | The results could not be written: a folder inside `derivatives/` is read-only for you. Ask for write access and launch again. Without write access on the pipeline folder the provenance file and `dataset_description.json` are not written either |
| `N failed` in the batch panel | Sessions that ended in *error*. Open each one and read its log with **Logs** |

!!! warning "To verify"
    The messages above come from the code and were not triggered on the stack (a launch starts a job). The batch
    warning text was read on the stack. The assetstore message reaches the worker as an HTTP 400 error and can be hard to
    read in the log.

Each job log also has the memory peak of the worker container, for example
`Container memory peak 9.8 GiB (limit 16.0 GiB)`. The peak includes the file cache. `limit not detected` means the
worker container has no memory limit, or the worker cannot read it. Logs of jobs run before alpha 2 do not have this line.

## You should now see

- The job in its final status, and its log readable with **Logs** or `run.log()`.
