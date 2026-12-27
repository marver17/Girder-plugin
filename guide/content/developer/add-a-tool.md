# Add a tool

**You need:** a tool you can run from the command line, a container image that holds it, a development stack
([Development stack](../install/dev-stack.md)), and admin access to register the worker.

This page is a summary. The full guide is `docs/aggiungere-un-worker.md` in the repository. Read it before you start. The
commands below are the ones to start with; the repository guide has the details.

## A new tool is a manifest and an image

You do not change the code of the server, the worker or the client.

1. **Manifest.** Write one YAML file for each command. It holds the parameters as on the command line, the command and
   the results. To group commands, add `suite: {id, title, group}`. `group` is optional and is one of
   `bias-correction`, `brain-extraction`, `registration`, `segmentation`, `diffusion`, `quality-control`, `surface`,
   `lesion`, `statistics`, `conversion`, `other`. In output names, `{entities}` (at the start) and `{suffix}` come from the input image:
   `{entities}_desc-n4_{suffix}.nii.gz`.

    Check the manifest with the same validator the server uses. It needs the development stack running:

    ```bash
    docker compose exec girder python -c "
    import yaml
    from girder_bids_hive.manifest import validate_manifest
    m = yaml.safe_load(open('/workspace/<folder>/<tool>.yaml'))
    validate_manifest(m)
    print('manifest ok')"
    ```

    A wrong manifest raises an error that names the field. Fix it and run the command again.

2. **Image.** Write a `Dockerfile.push` on top of the tool image, following `lst-worker/`. Copy your manifests into it
   and set `WORKER_MANIFEST_DIR` to that folder. The worker then offers only those tools.
3. **Register, assign and approve.** Start the worker, add it in the admin page, run **Test**, click **Assign**, save,
   then **Approve** each manifest ([Workers](../admin/workers.md)).
4. **Try it** on one session, and check the files under `derivatives/`.

Code is still needed for: inputs taken from derivatives, input files passed without a flag, numeric summaries of the
results, and the cohort table. The full guide is `docs/aggiungere-un-worker.md`.

!!! warning "Manifest changes need Approve"
    Any change to a manifest, including a new image, needs **Test** and **Approve** again.

!!! warning "To verify"
    This procedure was tested with two test manifests in the automated tests, not with a real tool image.
