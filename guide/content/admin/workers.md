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
| Secret | Generated on save and shown once: copy it into the worker's `WORKER_SECRET`. Later the page shows only *set*. **Regenerate**, or a changed name, mode or URL, issues a new one |
| (no header) | The actions: **Test** (push) or **Last contact** (pull), and **Remove** |

## Add a worker

1. Click **Add worker**.
2. Enter a name, choose the mode, and enter the URL (push) and the tools.
3. Tick **Enabled**.
4. Click **Save configuration**. The secret appears in the row. Copy it now: after you leave the page you cannot see it again.
5. Start the worker with the secret ([Remote workers](../install/remote-workers.md)).

Until you save, **Test** is disabled and its tooltip says *Save first*. Save the row before you start the worker.

A worker image can offer many tools, for example the commands of one software suite. You do not need to type their
names: see [Assign the tools a worker offers](#assign-the-tools-a-worker-offers).

## Test and Approve

The page tests workers by itself, when it opens and after **Save configuration**: every saved push worker that is
**Enabled**, and every saved pull worker (which shows its last contact).

1. Open the Workers page and wait for the result under each row. To test again, click **Test** (push) or
   **Last contact** (pull).
2. Read the result:

    | Result under the row | Meaning | What to do |
    |---|---|---|
    | `idle, tools: <tool>`, then one line `<tool>: manifest v<N> approved` for each manifest the worker reports | The worker answers and its manifests are approved | Nothing |
    | `last contact <date>, version <version>, tools: <tool>` | A pull worker called Girder at that time | Check that the time is recent |
    | Yellow line `<tool>: manifest v<N> changed since the approved v<M>: <tool> jobs are not sent to this worker until it is approved` | The worker offers a manifest that differs from the approved one | Read **details**, then click **Approve** |
    | Yellow line `<tool>: manifest v<N> not approved (...)` | Never approved. MRIQC runs its built-in task; the other tools cannot be launched | Read **details**, then click **Approve** |
    | Yellow line `<tool>: manifest v<N> approved, the worker offers new display options` | Same command; only the grouping of the parameters in the form changed (advanced options) | Click **Update**. Jobs keep running meanwhile |
    | `Unreachable (ConnectionError)` | Girder cannot reach the URL | Start the container, check the URL and the Docker network |

3. Click **Approve** on each yellow line you accept. Before you do, read **details**: command, parameters with their
   flags and accepted values, input files, outputs, resources and digest.
4. Approve again after any change to a manifest, including a new image.

You should now see `manifest v<N> approved` for each tool.

## Assign the tools a worker offers

The **Test** result also lists the tools that the worker offers but that are not in its **Tools** column, as
`<suite> / <tool>: manifest v<N> offered, not assigned`.

1. Read **details**.
2. Click **Assign**. The tool name is added to the **Tools** column.
3. Click **Save configuration**. The page tests the worker again.
4. Click **Approve** on the tool.

A red message under a tool means that the manifest is not valid. The message names the field. Such a tool has no
**Approve** button: fix the manifest in the worker image.

## Revoke a worker

- Untick **Enabled**, or click **Regenerate** (the old secret stops working), then click **Save configuration**.
- A pull worker loses its token at once. Its running jobs go back to the queue, or to *error* when the retries are used up.
- A push worker keeps running the jobs already sent to it. Cancel them from the job list if needed.

## Save the settings

**Save configuration** saves the whole page: the workers, the panel modes, the users allowed to run tools and the
results widget. A change in one section is not saved on its own.

## You should now see

- The worker row with its mode, URL, tools and *set* (or the new secret, right after it was generated).
- A successful **Test** (push) or a recent *Last contact* (pull), and the approved manifest of each tool.
