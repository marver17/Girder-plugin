# Known issues

To report a problem, open an issue on [GitHub](https://github.com/marver17/NeuroGirder/issues). Never attach patient
data, passwords, tokens or worker secrets. Report security problems privately, with GitHub's private vulnerability
reporting on the repository, not in a public issue.

Status **open**: no fix yet. Status **fixed in the next release**: the fix is made but not released. The numbers are
this page's own references, not GitHub issue numbers: do not use them in `Fixes #…`. Some issues have none.

## Launching and running jobs

### #99 A single failed upload can fail a whole job

- **Affects:** users, deployers
- **Status:** fixed in the next release
- **Symptom:** a long job (for example `recon-all`) ends in error while it uploads results, after the computation
  succeeded. The proxy answered `502` to one upload. The results of that job are lost.
- **Workaround:** launch the session again. The computation starts from the beginning.

The next release keeps idle connections open longer, which removes the probable cause. The worker still does not
retry a failed upload.

- **Help wanted:** retry of failed uploads in the tool worker (`hive-worker`), without creating duplicate files.

### #100 A mask such as `*_FLAIR_roi.nii.gz` is taken for a FLAIR

- **Affects:** users
- **Status:** fixed in the next release
- **Symptom:** a session with one real image and one mask or derived file is reported as having several images. A
  batch skips it. This applies to every tool and image type.
- **Workaround:** launch each skipped session alone and choose the right file in the list. In Python, pass the file
  ID of each input, for example `t1w=<file-id>` and `flair=<file-id>` for LST-AI. See
  [Launch a tool](user/launch-tool.md#several-images-for-one-input).
- **Help wanted:** per-dataset exceptions for non-BIDS file names, in the BIDS Hive server.

### #88 The reason of a queued job can be wrong when you have several workers

- **Affects:** users, admins
- **Status:** open
- **Symptom:** the job says `Waiting for a worker with at least N GiB of memory`, or that a manifest
  `differs from the approved one`. In fact the suitable worker is only busy.
- **Workaround:** wait for the suitable worker to finish. If the job does not start, check the
  [Workers](admin/workers.md) page.
- **Help wanted:** the queue reason in the BIDS Hive server (job dispatch).

### #85 The "completed" notice does not say which session

- **Affects:** users
- **Status:** open
- **Symptom:** the pop-up notice says that a tool completed, but not for which session.
- **Workaround:** check **My jobs** or the session page.
- **Good first contribution:** the notice text in the BIDS Hive web client.

### #95 Some MRIQC options are not available

- **Affects:** users
- **Status:** open
- **Symptom:** you cannot set `--task-id`, `--run-id` or `--echo-id`.
- **Workaround:** on a single session, uncheck the files you do not want in **Files to process**.
- **Good first contribution:** the MRIQC manifest of the tool worker.

## Install and operate

### #65 FreeSurfer on Kubernetes needs a large image disk

- **Affects:** deployers
- **Status:** open
- **Symptom:** a node with an image disk of about 52 GB cannot hold the FreeSurfer image (about 41 GB in
  containerd).
- **Workaround:** set `discard_unpacked_layers = true` in containerd, or use an image disk larger than 75 GB.

## Security

Run only tool images that you trust. A tool image can see the data of the jobs that it runs. An admin must check where
an image comes from before the worker is enabled. **Approve** checks the manifest of a tool, not the content of its
image.

### A tool can read the access token of its own job

- **Affects:** admins, deployers
- **Status:** open
- **What is exposed:** the temporary token of the running job, to the tool that runs it. A faulty or malicious tool
  could use it until the job ends, on the same data that the job already has.
- **Mitigation:** run only trusted tool images, approved by an admin.

### Older worker images let a tool read the worker secret

- **Affects:** admins, deployers
- **Status:** fixed in 1.0.0b2
- **What is exposed:** with worker images older than 1.0.0b2, a tool could read the secret of its worker.
- **Action:** rebuild all worker images. If you ran older images, select **Regenerate** for each secret on the
  [Workers](admin/workers.md) page. Keep the worker containers running as a non-root user.

### Live notifications continue after access is removed

- **Affects:** users, admins
- **Status:** open
- **What is exposed:** if a user loses read access while a job that they launched is running, they still receive the
  live title, status, progress and log of that job until it ends. The job list already hides it.
- **Workaround:** cancel the running jobs of that user before you remove the access.

## Help fix an issue

1. Comment on the GitHub issue of the problem, or open
   [a new issue](https://github.com/marver17/NeuroGirder/issues), before you start work.
2. Send a pull request.

Security problems go through private vulnerability reporting, never through a public issue or pull request.

See [CONTRIBUTING.md](https://github.com/marver17/NeuroGirder/blob/main/CONTRIBUTING.md). Entries marked
**Good first contribution** or **Help wanted** are good places to start.
