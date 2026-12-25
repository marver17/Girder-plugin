# Workers

**You need:** an admin account, the worker container running (or a host that can reach Girder), and the secret that the
admin page shows for the worker.

A worker is a tool image built from `hive-worker/`. Each tool has a manifest that describes its parameters and outputs.
An admin approves each manifest before the tool can run. Workers are registered in **Admin console → Plugins → BIDS
Hive → Configure Plugin**, in the section **Workers**. Container setup is in [Remote workers](../install/remote-workers.md).

## Columns of the table

| Column | Meaning |
|---|---|
| Name | Unique name you choose, for example `mriqc-worker` |
| Mode | **Girder delivers** (push) or **Worker asks** (pull) |
| URL | The address Girder calls. Push only. Plain `http` only on internal networks (Docker, Kubernetes, private IP) |
| Tools (comma separated) | Tools the worker offers, for example `mriqc` |
| Enabled | Ticked: the worker takes jobs |
| Secret | Generated on save. Copy it into the worker's `WORKER_SECRET`. **Regenerate** issues a new one |
| Actions | **Test** (push) or **Last contact** (pull), and **Remove** |

## Add a worker

1. Click **Add worker**.
2. Enter a name, choose the mode, and enter the URL (push) and the tools.
3. Tick **Enabled**.
4. Click **Save configuration**. The secret appears in the row. Copy it now.
5. Start the worker with the secret ([Remote workers](../install/remote-workers.md)).

Until you save, **Test** is disabled and its tooltip says *Save first*. Save the row before you start the worker.

## Test and Approve

1. Click **Test** on the worker row (push). For a pull worker, check the *Last contact* time instead.
2. Read the result under the row:

    | Result | Meaning | What to do |
    |---|---|---|
    | `idle, tools: <tool>` and the manifest is approved | The worker answers and its manifest is approved | Nothing |
    | `Unreachable (ConnectionError)` | Girder cannot reach the URL | Start the container, check the URL and the Docker network |
    | A manifest marked as new or changed | The manifest is not approved yet | Approve it |

3. Approve each manifest you want to use. Approve again after any change to the manifest, including a new image.

You should now see each tool with its approved manifest and version.

!!! warning "To verify"
    The texts of the results and the Approve control were read from the web client. The Workers page was not captured on
    screen for this pass. Check the labels on your stack.

## Revoke a worker

- Untick **Enabled**, or click **Regenerate** (the old secret stops working), then click **Save configuration**.
- A pull worker loses its token at once. Its running jobs go back to the queue, or to *error* when the retries are used up.
- A push worker keeps running the jobs already sent to it. Cancel them from the job list if needed.

## Save the settings

**Save configuration** saves the whole page: the workers, the panel modes, the users allowed to run tools and the
results widget. A change in one section is not saved on its own.

## You should now see

- The worker row with its mode, URL, tools and a secret.
- A successful **Test** (push) or a recent *Last contact* (pull), and the approved manifest of each tool.
