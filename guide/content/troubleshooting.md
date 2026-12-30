# Troubleshooting

| Symptom | Check | Fix |
|---|---|---|
| Girder does not answer on port 8080 | `docker compose ps`: the `girder` container is healthy. Port 8080 is free | Start or restart the stack. This row is for the development stack: the Docker deployment is served over HTTPS on `NGINX_HTTPS_PORT` |
| A worker shows *Unreachable (ConnectionError)* | The container is running. The URL and the Docker network are right | Start the container, fix the URL, attach it to the Girder network. See [Workers](admin/workers.md) |
| Girder exits at start, the log has `GIRDER_ADMIN_PASSWORD` | The admin account is created or reset, and the password in `.env` is empty or `changeme_admin` | Set your own `GIRDER_ADMIN_PASSWORD` in `.env`, then `docker compose up -d`. See [Docker deployment](install/deployments.md) |
| Port 8081 or 15672 does not answer from another machine | In the Docker deployment these ports listen on `127.0.0.1` only (by design) | Use an SSH tunnel, see [Ports to firewall](install/deployments.md#ports-to-firewall) |
| The browser shows a certificate warning for the host name | The CA is not trusted, or the name is not in the certificate (`DIADEMA_PUBLIC_HOST`, `DIADEMA_EXTRA_SAN`) | Trust `ca.crt` (see [Docker deployment](install/deployments.md)). A name set after the first start needs a new certificate |
| A worker container exits at once | `docker compose logs <service>`: a missing `WORKER_SECRET` makes it exit | Register the worker, copy its secret into `.env` or the environment, start it again |
| A job stays *queued* | Read the reason of the job | See [My job stays queued](#my-job-stays-queued) |
| A job ends in error with *insufficient free space* | The assetstore disk is below the reserve (10 GiB by default) | Free disk space, or lower the reserve. See [Docker deployment](install/deployments.md) |
| `ResultsExist` on launch | The variant already has results for that session | Use a new variant name, or `replace=True` / `--replace`. See [Variants](user/variants.md) |
| `ResultsNotAvailable` on `run.results()` | The session was relaunched after this job, or the job is not completed | Use the latest job: `ses.run_of("<tool>").results()`. The older job has no results left |
| `NotFound: Expected a Girder path or folder id` | `h.dataset(...)` got a name | Use a path such as `/collection/<name>/<dataset>`, or an id. `h.datasets()` lists the names |
| `No credentials` in Python | `connect()` did not find `GIRDER_API_KEY`, and it ignores `GIRDER_TOKEN` | Set `GIRDER_API_KEY`, or pass `token=` read from your environment |
| The command line says *No credentials* | Neither `GIRDER_API_KEY` nor `GIRDER_TOKEN` is set | Export one of them. Never pass the key as an argument |
| An upload of a dataset name fails with *The destination already contains ...* (409) | A dataset with the same name is already in the destination | Use another name (`--name` or **Dataset name at the destination**), or delete the old folder first |
| Upload stops with `Conflict` | The staging folder has files that are not in your local folder | Check the local folder. Use `--prune` only if you are sure |
| A `sub_01` or `ses_01` folder gets no BIDS Hive panel and is skipped by a batch | Folder names use an underscore: BIDS uses a hyphen | Rename the folders to `sub-01` and `ses-01`. See [Launch a tool](user/launch-tool.md) |
| A yellow warning `anat/ is outside the ses-* folders` in the batch panel | A subject has `ses-*` folders and data folders next to them | Move the data folders into a `ses-*` folder. The sessions still run meanwhile. See [Launch a tool](user/launch-tool.md) |
| The browser shows an old page after an update | The image was not rebuilt, or the browser cache holds the old bundle | Rebuild the stack with `docker compose up -d --build`, then reload the page without the cache |

## My job stays queued

**You need:** the job ID or the session page. You see the reason only if you launched the job or you are an admin.

1. Find the reason. Open the session: it is under the **Queued…** button. In a batch, it is in the table. On the
   command line, run `girder-bids job <job-id>`.
2. Match the message:

    | Message | Meaning | What an admin does ([Workers](admin/workers.md)) |
    |---|---|---|
    | `No enabled worker offers '<tool>': ask an admin (Workers page)` | No enabled worker has the tool in its list | Enable a worker, or add the tool to it, then **Save configuration** |
    | `A worker offers a manifest for '<tool>' that differs from the approved one: an admin can check it (Workers page)` | The worker image and the approved manifest do not match | Click **Approve** on the yellow line, or update the worker image |
    | `Waiting for a worker with at least N GiB of memory` | The manifest asks for more memory than the worker declares | Raise the container memory limit (or set `WORKER_MEMORY_GB` when it has none), then restart the worker |
    | No message | The workers are busy, or a worker is not reachable | Wait. Then check **Test** or *Last contact* |

You should now see the button change to **Running…** once a worker takes the job.

If nothing here matches, collect the job ID, the time and the exact message, and ask the administrator. Do not send patient
data with the report.
