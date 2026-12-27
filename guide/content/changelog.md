# Changelog

The changelogs of each plugin are in the repository:

- `bids_hive/CHANGELOG.md`
- `bids_import/CHANGELOG.md`
- `nifti_viewer/CHANGELOG.md`
- `oauth2/CHANGELOG.md`
- `girder-bids-client/CHANGELOG.md`

Versions (the suite is in beta; OAuth2 is unchanged):

| Part | Version |
|---|---|
| BIDS Hive | 1.0.0b2 |
| BIDS Import | 1.0.0b1 |
| NIfTI Viewer | 1.1.0b2 |
| hive-worker (tool images) | 1.0.0b2 |
| girder_bids (Python client) | 1.0.0b2 |
| OAuth2 Login | 1.0.0 |

The QC review sets are still **alpha**: see [QC review](user/qc.md).

Third-party software and licenses are listed in the `NOTICE` file at the root of the repository.

## Unreleased (guide)

- A new tool or suite needs only manifests and an image ([Add a tool](developer/add-a-tool.md)); **Assign** on the
  [Workers](admin/workers.md) page. The FreeSurfer manifest changed (`suite: freesurfer`): run **Test** and **Approve**
  again after the update.
- New admin page: [Customize the instance](admin/customize.md). It covers the name, contact, privacy link and banner
  color (Server configuration), the front page with the Homepage plugin, and the BIDS Hive banner and landing
  collection (`diadema.instance`, read with `GET /api/v1/bids_hive/instance`).
- Customize page (new app, not released): the logo is set there (PNG or JPEG, at most 200 KB). The classic procedure
  stays as an alternative.
- Customize guide: the login page of the new app has "Create an account" and "Forgot your password?", which point users
  to the contact address of the instance. The login background cannot be customized.

## 1.0.0b2 (alpha 2)

Read [Upgrade from alpha 1](install/upgrade-backup.md#upgrade-from-alpha-1-100b1) before you update.

- Jobs that need more memory than a worker has wait, and say so. A tool killed for lack of memory ends in error.
- A queued job says why it waits: in the session panel and the batch table (to who launched it and to admins), in
  `girder-bids job`, in `Run.queue_reason()` and in the `wait()` timeout message.
- A job that goes back to the queue because its worker stopped or was revoked shows that cause.
- The progress notice of a cancelled or failed job now closes.
- `run.download()` and the batch download include the `README` of the derivative.
- The provenance files record the effective resources (`nprocs`, `mem_gb`, `openmp`, `threads`) when the worker reports
  them. This needs rebuilt worker images.
- The Workers page tests workers when it opens and highlights a manifest that differs from the approved one.
- Derivatives have a `README`, the container image when known, and provenance files without the user.
- The Python client retries reads when Girder is briefly unavailable.
- Viewer: orientation letters in the top-left corner, with a switch; smoother 3D rotation.
