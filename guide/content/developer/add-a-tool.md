# Add a tool

**You need:** a tool you can run from the command line, a container image that holds it, a development stack
([Development stack](../install/dev-stack.md)), and admin access to register the worker.

This page is a summary. The full guide is `docs/aggiungere-un-worker.md` in the repository. Read it before you start. The
commands below are the ones to start with; the repository guide has the details.

## Checklist

1. **Manifest.** Write `hive-worker/hive_worker/manifests/<tool>.yaml`. It holds the parameters as on the command line, the
   command, the results and the display widgets. Write Python code (`run(ctx, params)`) only if the manifest cannot express
   the tool.

    Check the manifest with the same validator the server uses. It needs the development stack running:

    ```bash
    docker compose exec girder python -c "
    import yaml
    from girder_bids_hive.manifest import validate_manifest
    m = yaml.safe_load(open('/workspace/hive-worker/hive_worker/manifests/<tool>.yaml'))
    validate_manifest(m, '<tool>')
    print('manifest ok')"
    ```

    A wrong manifest raises an error that names the field. Fix it and run the command again.

2. **Image.** Write a `Dockerfile.push` on top of `hive-worker`, following `freesurfer-worker/` or `lst-worker/`.
3. **Server.** Add the entry in `_TOOL_CONFIG` in `bids_hive/girder_bids_hive/rest.py`. The session route goes through the
   shared helpers, so batch launches work too. A subject without sessions has no `session_label` in the job kwargs (the key
   is omitted, never `null`): read it with `kwargs.get("session_label")`, and build names without `_ses-` when it is missing. Status changes go through `update_diadema_tool` and `update_diadema_tool_on_folder`,
   and any change to the status propagation must be mirrored in both directions.
4. **Register and approve.** Start the worker, add it in the admin page ([Workers](../admin/workers.md)), run **Test**, then
   **Approve** each manifest.
5. **Tests.** `hive-worker/tests/` for the tool, and a module in `bids_hive/plugin_tests/` for the server side.
6. **Docs.** Update `docs/aggiungere-un-worker.md`, and the lessons in `docs/lezioni-worker.md`. Add the tool page to this
   guide, with its parameters and outputs.

!!! warning "Manifest changes need Approve"
    Any change to a manifest, including a new image, needs **Test** and **Approve** again.

!!! warning "To verify"
    The validator command was run on the development stack with the MRIQC manifest. The other steps are the checklist of the
    repository guide and were not repeated here.
