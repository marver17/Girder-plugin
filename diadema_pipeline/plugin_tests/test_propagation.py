"""
Test della propagazione di stato item <-> sessione BIDS (pacchetto F0.a).
Descrivono il comportamento CORRETTO (sessione = fonte di verita' di una run
di sessione; mai regressione della sessione; reset/cancel che raggiungono gli
item; appartenenza alla sessione = item NIfTI nelle sottocartelle della sessione).
"""

import json

import pytest

pytestmark = pytest.mark.plugin("diadema_pipeline")
from girder.models.folder import Folder
from girder.models.item import Item
from girder_jobs.models.job import Job

# La fixture no_dispatch e' definita in test_batch.py (nessun broker Celery).
from .test_batch import no_dispatch  # noqa: F401

TOOL = "freesurfer"
NAMES = ("sub-01_ses-01_T1w", "sub-01_ses-01_T2w", "sub-01_ses-01_FLAIR")


@pytest.fixture
def admin_user(admin):
    return admin


def _make_session(owner, names=NAMES, ext=".nii.gz", nifti=True, root_name="DS",
                  subject="sub-01"):
    """sub-01/ses-01/anat con item NIfTI (campo `nifti`); ritorna (ses, [item])."""
    root = Folder().createFolder(owner, root_name, parentType="user", creator=owner,
                                 reuseExisting=True)
    sub = Folder().createFolder(root, subject, parentType="folder", creator=owner)
    ses = Folder().createFolder(sub, "ses-01", parentType="folder", creator=owner)
    anat = Folder().createFolder(ses, "anat", parentType="folder", creator=owner)
    items = []
    for n in names:
        it = Item().createItem(n + ext, owner, anat)
        if nifti:
            it["nifti"] = {"meta": {}, "files": []}
            it = Item().save(it)
        items.append(it)
    return ses, items


def _set_item(item, status, tool=TOOL, **extra):
    fields = {f"diadema.{tool}.{k}": v for k, v in extra.items()}
    if status is not None:
        fields[f"diadema.{tool}.status"] = status
    Item().update({"_id": item["_id"]}, {"$set": fields}, multi=False)


def _set_session(ses, status, tool=TOOL):
    Folder().update({"_id": ses["_id"]},
                    {"$set": {f"diadema.{tool}.status": status}}, multi=False)


def _tool(doc, tool=TOOL):
    return ((doc.get("diadema") or {}).get(tool)) or {}


def _item(item, tool=TOOL):
    return _tool(Item().load(item["_id"], force=True), tool)


def _session(ses, tool=TOOL):
    return _tool(Folder().load(ses["_id"], force=True), tool)


def _put(server, user, path, data):
    return server.request(path=path, method="PUT", user=user,
                          type="application/json", body=json.dumps(data))


def _put_item(server, user, item, data, tool=TOOL):
    return _put(server, user, f"/diadema_pipeline/{item['_id']}/processing/{tool}", data)


def _put_session(server, user, ses, data):
    return _put(server, user,
                f"/diadema_pipeline/session/{ses['_id']}/processing/{TOOL}", data)


def _post(server, user, ses, action, tool=TOOL, params=None, **kw):
    return server.request(path=f"/diadema_pipeline/session/{ses['_id']}/{action}/{tool}",
                          method="POST", user=user, params=params or {}, **kw)


# ── A. sessione -> item ──────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["queued", "running", "uploading", "cancelling"])
def test_session_active_status_fans_out_to_items(server, fsAssetstore, admin_user, status):
    ses, items = _make_session(admin_user)
    assert _put_session(server, admin_user, ses, {"status": status}).status == "200 OK"
    assert [_item(i).get("status") for i in items] == [status] * 3


@pytest.mark.parametrize("status", ["error", "cancelled"])
def test_session_error_or_cancelled_reaches_active_items_only(
        server, fsAssetstore, admin_user, status):
    ses, (active, done, untouched) = _make_session(admin_user)
    _set_item(active, "running")
    _set_item(done, "completed", results={"cnr": 1.5})
    assert _put_session(server, admin_user, ses, {"status": status}).status == "200 OK"
    assert _item(active)["status"] == status
    assert _item(done) == {"status": "completed", "results": {"cnr": 1.5}}
    assert "status" not in _item(untouched)


def test_session_completed_clears_active_items_status_keeps_other_fields(
        server, fsAssetstore, admin_user):
    ses, (active, done, _) = _make_session(admin_user)
    _set_item(active, "uploading", job_id="j1")
    _set_item(done, "completed", results={"cnr": 1.5})
    assert _put_session(server, admin_user, ses, {"status": "completed"}).status == "200 OK"
    assert _session(ses)["status"] == "completed"
    assert "status" not in _item(active)
    assert _item(active)["job_id"] == "j1"
    assert _item(done) == {"status": "completed", "results": {"cnr": 1.5}}


# ── B. item -> sessione: mai regressione ─────────────────────────────────────


@pytest.mark.parametrize("terminal", ["completed", "error", "cancelled"])
def test_item_update_does_not_regress_terminal_session(
        server, fsAssetstore, admin_user, terminal):
    """Scenario FreeSurfer: sessione completa, T1w scrive 'completed' mentre
    gli altri item sono ancora 'uploading'."""
    ses, (t1, t2, flair) = _make_session(admin_user)
    _set_item(t2, "uploading")
    _set_item(flair, "uploading")
    _set_session(ses, terminal)
    assert _put_item(server, admin_user, t1, {"status": "completed"}).status == "200 OK"
    assert _item(t1)["status"] == "completed"
    assert _session(ses)["status"] == terminal


def test_item_update_after_completed_session_does_not_block_next_run(
        server, fsAssetstore, admin_user, no_dispatch):
    ses, (t1, t2, _) = _make_session(admin_user)
    _set_item(t2, "uploading")
    _set_session(ses, "completed")
    _put_item(server, admin_user, t1, {"status": "completed"})
    resp = _post(server, admin_user, ses, "run")
    assert resp.status == "200 OK", resp.json


def test_item_update_aggregates_while_session_active(server, fsAssetstore, admin_user):
    ses, (t1, t2, flair) = _make_session(admin_user)
    _set_session(ses, "running")
    _set_item(t2, "running")
    _set_item(flair, "completed")
    _put_item(server, admin_user, t1, {"status": "completed"})
    assert _session(ses)["status"] == "running"  # t2 ancora attivo


def test_item_error_while_session_active_marks_session_error(
        server, fsAssetstore, admin_user):
    ses, (t1, t2, _) = _make_session(admin_user)
    _set_session(ses, "running")
    _set_item(t2, "running")
    _put_item(server, admin_user, t1, {"status": "error"})
    assert _session(ses)["status"] == "error"


def test_item_all_completed_while_session_active_completes_session(
        server, fsAssetstore, admin_user):
    ses, items = _make_session(admin_user)
    _set_session(ses, "running")
    for i in items[1:]:
        _set_item(i, "completed")
    _put_item(server, admin_user, items[0], {"status": "completed"})
    assert _session(ses)["status"] == "completed"


# ── C. reset e cancel a livello sessione ─────────────────────────────────────


def test_session_run_while_cancelling_is_409(server, fsAssetstore, admin_user, no_dispatch):
    ses, _ = _make_session(admin_user)
    _set_session(ses, "cancelling")
    assert _post(server, admin_user, ses, "run").status == "409 Conflict"


def test_session_reset_clears_status_on_items(server, fsAssetstore, admin_user):
    ses, items = _make_session(admin_user)
    _set_session(ses, "running")
    _set_item(items[0], "running", job_id="j1")
    _set_item(items[1], "error")
    resp = _post(server, admin_user, ses, "reset")
    assert resp.status == "200 OK"
    assert _session(ses)["status"] == "cancelled"
    for i in items:
        assert "status" not in _item(i)
    assert _item(items[0])["job_id"] == "j1"


def test_session_cancel_sets_cancelling_on_active_items_only(
        server, fsAssetstore, admin_user):
    ses, (active, done, untouched) = _make_session(admin_user)
    job = Job().createJob(title="t", type="diadema", user=admin_user)
    Folder().update({"_id": ses["_id"]}, {"$set": {
        f"diadema.{TOOL}.status": "running", f"diadema.{TOOL}.job_id": str(job["_id"])}})
    _set_item(active, "running")
    _set_item(done, "completed")
    resp = _post(server, admin_user, ses, "cancel")
    assert resp.status == "200 OK", resp.json
    assert _session(ses)["status"] == "cancelling"
    assert _item(active)["status"] == "cancelling"
    assert _item(done)["status"] == "completed"
    assert "status" not in _item(untouched)


# ── D. appartenenza alla sessione calcolata ad ogni chiamata ─────────────────


def _ids(items):
    return {i["_id"] for i in items}


def test_item_without_nifti_field_but_nii_gz_name_gets_fan_out(
        server, fsAssetstore, admin_user):
    """Caso import da assetstore: nome .nii.gz, nessun campo `nifti`."""
    from girder_diadema_pipeline.rest import _list_session_nifti_items

    ses, items = _make_session(admin_user, nifti=False)
    assert _ids(_list_session_nifti_items(ses)) == _ids(items)
    _put_session(server, admin_user, ses, {"status": "running"})
    assert [_item(i).get("status") for i in items] == ["running"] * 3


def test_item_with_nifti_field_and_no_extension_is_listed(
        server, fsAssetstore, admin_user):
    from girder_diadema_pipeline.rest import _list_session_nifti_items

    ses, items = _make_session(admin_user, ext="")
    _, other = _make_session(admin_user, names=("x",), ext="", root_name="DS2")
    assert _ids(_list_session_nifti_items(ses)) == _ids(items)
    assert not _ids(other) & _ids(_list_session_nifti_items(ses))


def test_non_nifti_item_is_not_listed(server, fsAssetstore, admin_user):
    from girder_diadema_pipeline.rest import _list_session_nifti_items

    ses, items = _make_session(admin_user)
    anat = Folder().findOne({"parentId": ses["_id"], "name": "anat"})
    Item().createItem("participants.tsv", admin_user, anat)
    assert _ids(_list_session_nifti_items(ses)) == _ids(items)


def test_moved_item_belongs_to_new_session(server, fsAssetstore, admin_user):
    old, (moved, stay, _) = _make_session(admin_user, root_name="DS-old")
    new, new_items = _make_session(admin_user, names=("sub-02_ses-01_T1w",),
                                   root_name="DS-new")
    new_anat = Folder().findOne({"parentId": new["_id"], "name": "anat"})
    Item().move(moved, new_anat)

    _put_session(server, admin_user, old, {"status": "running"})
    assert _item(stay)["status"] == "running"
    assert "status" not in _item(moved)

    _put_session(server, admin_user, new, {"status": "queued"})
    assert _item(moved)["status"] == "queued"


# ── D2. isolamento delle copie ───────────────────────────────────────────────


def _private_folder(u):
    return Folder().findOne({"parentId": u["_id"], "parentCollection": "user",
                             "name": "Private"})


def _make_copies(admin_user, other, ses, items):
    """Copia un item e l'intera sessione nella cartella privata dell'altro utente."""
    dest = _private_folder(other)
    item_copy = Item().copyItem(items[0], other, folder=dest)
    folder_copy = Folder().copyFolder(ses, parent=dest, parentType="folder",
                                      creator=other)
    # copyFolder crea la cartella; il contenuto lo copia copyFolderComponents (in REST
    # gira in un task). Creator admin: childFolders(user=creator) filtra per il READ
    # dell'utente, e `other` non legge le sottocartelle della sessione originale.
    Folder().copyFolderComponents(ses, folder_copy, admin_user, None)
    # la copia della sessione deve essere una sessione a sé, con i suoi item
    assert len(_list_copy_items(folder_copy)) == len(items)
    return item_copy, folder_copy


def _copies_diadema(item_copy, folder_copy):
    snap = {"item": Item().load(item_copy["_id"], force=True).get("diadema")}
    from girder_diadema_pipeline.rest import _list_session_nifti_items
    snap["folder"] = Folder().load(folder_copy["_id"], force=True).get("diadema")
    snap["folder_items"] = {str(i["_id"]): i.get("diadema")
                            for i in _list_session_nifti_items(folder_copy)}
    return snap


def test_run_cancel_reset_on_original_do_not_touch_copies(
        server, fsAssetstore, admin_user, user, no_dispatch):
    ses, items = _make_session(admin_user)
    _set_item(items[0], "completed", results={"cnr": 1})
    item_copy, folder_copy = _make_copies(admin_user, user, ses, items)
    before = _copies_diadema(item_copy, folder_copy)

    assert _post(server, admin_user, ses, "run", params={"force": "true"}).status == "200 OK"
    assert _copies_diadema(item_copy, folder_copy) == before
    assert _post(server, admin_user, ses, "cancel").status == "200 OK"
    assert _copies_diadema(item_copy, folder_copy) == before
    assert _post(server, admin_user, ses, "reset").status == "200 OK"
    assert _copies_diadema(item_copy, folder_copy) == before


def test_session_fan_out_does_not_touch_copies(server, fsAssetstore, admin_user, user):
    ses, items = _make_session(admin_user)
    item_copy, folder_copy = _make_copies(admin_user, user, ses, items)
    before = _copies_diadema(item_copy, folder_copy)
    _put_session(server, admin_user, ses, {"status": "running"})
    assert _copies_diadema(item_copy, folder_copy) == before


def test_copy_error_does_not_drive_original_session_to_error(
        server, fsAssetstore, admin_user, user):
    ses, items = _make_session(admin_user)
    _set_session(ses, "running")
    for i in items:
        _set_item(i, "running")
    item_copy, folder_copy = _make_copies(admin_user, user, ses, items)
    copy_in_folder = next(iter(_list_copy_items(folder_copy)))

    assert _put_item(server, user, item_copy, {"status": "error"}).status == "200 OK"
    assert _put_item(server, user, copy_in_folder, {"status": "error"}).status == "200 OK"
    assert _session(ses)["status"] == "running"
    assert [_item(i)["status"] for i in items] == ["running"] * 3


def _list_copy_items(folder_copy):
    from girder_diadema_pipeline.rest import _list_session_nifti_items
    return _list_session_nifti_items(folder_copy)


# ── Dispatch: gli item della sessione diventano 'queued' ─────────────────────


def test_forced_run_requeues_completed_items_and_item_completed_keeps_session_open(
        server, fsAssetstore, admin_user, no_dispatch):
    ses, items = _make_session(admin_user)
    for i in items:
        _set_item(i, "completed", results={"old": 1})
    _set_session(ses, "completed")

    resp = _post(server, admin_user, ses, "run", params={"force": "true"})
    assert resp.status == "200 OK", resp.json
    assert [_item(i)["status"] for i in items] == ["queued"] * 3

    # un item che torna 'completed' non chiude la sessione (era mriqc: ora MRIQC e' pull e
    # PUT processing e' 403; la propagazione item->sessione resta in vigore per freesurfer/lstai)
    assert _put_item(server, admin_user, items[0], {"status": "completed"}).status == "200 OK"
    assert _session(ses)["status"] == "queued"
    assert _item(items[1])["status"] == "queued"


# ── Cancel su sessione gia' in 'cancelling' ──────────────────────────────────

_ERROR, _CANCELED, _RUNNING, _CANCELING = 4, 5, 2, 824


def _cancelling_session(admin_user, job_status):
    ses, (a, b, c) = _make_session(admin_user)
    job = Job().createJob(title="t", type="diadema", user=admin_user)
    Job().update({"_id": job["_id"]}, {"$set": {"status": job_status}})
    Folder().update({"_id": ses["_id"]}, {"$set": {
        f"diadema.{TOOL}.status": "cancelling",
        f"diadema.{TOOL}.job_id": str(job["_id"])}})
    _set_item(a, "cancelling")
    _set_item(b, "running")
    _set_item(c, "completed")
    return ses, (a, b, c), job


@pytest.mark.parametrize("job_status", [_ERROR, _CANCELED])
def test_cancel_on_cancelling_session_with_terminal_job_closes_session(
        server, fsAssetstore, admin_user, job_status):
    ses, (a, b, c), job = _cancelling_session(admin_user, job_status)
    resp = _post(server, admin_user, ses, "cancel")
    assert resp.status == "200 OK", resp.json
    assert Job().load(job["_id"], force=True)["status"] == job_status
    assert _session(ses)["status"] == "cancelled"
    assert _item(a)["status"] == "cancelled"
    assert _item(b)["status"] == "cancelled"
    assert _item(c)["status"] == "completed"


@pytest.mark.parametrize("job_status", [_RUNNING, _CANCELING])
def test_cancel_on_cancelling_session_with_active_job_is_idempotent(
        server, fsAssetstore, admin_user, job_status):
    ses, (a, b, c), job = _cancelling_session(admin_user, job_status)
    resp = _post(server, admin_user, ses, "cancel")
    assert resp.status == "200 OK", resp.json
    assert Job().load(job["_id"], force=True)["status"] == job_status
    assert _session(ses)["status"] == "cancelling"


def test_cancel_batch_on_cancelling_session_with_terminal_job(
        server, fsAssetstore, admin_user):
    from girder_diadema_pipeline.models.batch import DiademaBatch

    ses, (a, b, c), job = _cancelling_session(admin_user, _ERROR)
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    batch = DiademaBatch().createBatch(
        creator=admin_user, tool_id=TOOL, root_folder=root, params={},
        targets=[{"folderId": str(ses["_id"]), "jobId": str(job["_id"]), "dispatch": "queued"}])
    resp = server.request(path=f"/diadema_pipeline/batch/{batch['_id']}/cancel",
                          method="POST", user=admin_user)
    assert resp.status == "200 OK", resp.json
    assert Job().load(job["_id"], force=True)["status"] == _ERROR
    assert _session(ses)["status"] == "cancelled"
    assert _item(b)["status"] == "cancelled"


# ── Le copie non ereditano lo stato dei job ──────────────────────────────────


def test_copy_does_not_inherit_diadema_state(server, fsAssetstore, admin_user, user):
    ses, items = _make_session(admin_user)
    job = Job().createJob(title="t", type="diadema", user=admin_user)
    Folder().update({"_id": ses["_id"]}, {"$set": {
        f"diadema.{TOOL}.status": "running", f"diadema.{TOOL}.job_id": str(job["_id"])}})
    for i in items:
        _set_item(i, "running", job_id=str(job["_id"]))
    item_copy, folder_copy = _make_copies(admin_user, user, ses, items)
    assert "diadema" not in Folder().load(folder_copy["_id"], force=True)
    assert "diadema" not in Item().load(item_copy["_id"], force=True)
    for i in _list_copy_items(folder_copy):
        assert "diadema" not in i


def test_folder_copy_in_local_worker_clears_diadema(
        server, fsAssetstore, admin_user, monkeypatch):
    """POST /folder/:id/copy gira come copyFolderTask nel worker `local`, dove il
    load() del plugin non viene chiamato: il binding deve arrivare dal worker plugin."""
    from girder import events
    from girder.tasks import copyFolderTask
    from girder_diadema_pipeline import copy_events, worker_entry

    ses, items = _make_session(admin_user)
    Folder().update({"_id": ses["_id"]}, {"$set": {f"diadema.{TOOL}.status": "running"}})
    for i in items:
        _set_item(i, "running")
    dest = _private_folder(admin_user)

    for name in ("model.item.copy.after", "model.folder.copy.after"):
        events.unbind(name, "diadema_pipeline")
    monkeypatch.setattr(worker_entry, "_patch_gw_signals", lambda: None)
    monkeypatch.setattr(worker_entry, "_setup_single_shot_shutdown", lambda: None)
    try:
        worker_entry.DiademaWorkerPlugin(object())
        copyFolderTask(folderId=str(ses["_id"]), parentType="folder",
                       parentId=str(dest["_id"]), name="ses-01", description="",
                       public=None, progress=False, userId=str(admin_user["_id"]))
    finally:
        copy_events.bind()

    copy = Folder().findOne({"parentId": dest["_id"], "name": "ses-01"})
    assert "diadema" not in copy
    copied = _list_copy_items(copy)
    assert len(copied) == len(items)
    assert all("diadema" not in i for i in copied)
    assert _session(ses)["status"] == "running"  # la sorgente resta com'era


def _uploading_session(admin_user, job_status):
    """FreeSurfer: job terminale (di solito SUCCESS), sotto-task di upload in corso."""
    ses, (a, b, c) = _make_session(admin_user)
    job = Job().createJob(title="t", type="diadema", user=admin_user)
    Job().update({"_id": job["_id"]}, {"$set": {"status": job_status}})
    Folder().update({"_id": ses["_id"]}, {"$set": {
        f"diadema.{TOOL}.status": "uploading", f"diadema.{TOOL}.job_id": str(job["_id"])}})
    _set_item(a, "uploading")
    return ses, (a, b, c), job


@pytest.mark.parametrize("job_status", [3, _ERROR])
def test_cancel_while_uploading_blocks_new_run_until_upload_closes(
        server, fsAssetstore, admin_user, no_dispatch, job_status):
    ses, (a, b, c), job = _uploading_session(admin_user, job_status)
    assert _post(server, admin_user, ses, "cancel").status == "200 OK"
    assert Job().load(job["_id"], force=True)["status"] == job_status  # job terminale intatto
    assert _session(ses)["status"] == "cancelling"
    assert _item(a)["status"] == "cancelling"
    # l'upload e' ancora in corso: una nuova run non deve partire
    assert _post(server, admin_user, ses, "run").status.startswith("409")
    # l'upload chiude la sessione: nessun item resta in 'cancelling'
    _put_session(server, admin_user, ses, {"status": "completed"})
    assert _session(ses)["status"] == "completed"
    assert "status" not in _item(a)


def test_second_cancel_while_uploading_closes_session(server, fsAssetstore, admin_user):
    """Via d'uscita se il sotto-task di upload e' morto."""
    ses, (a, b, c), job = _uploading_session(admin_user, 3)
    assert _post(server, admin_user, ses, "cancel").status == "200 OK"
    assert _post(server, admin_user, ses, "cancel").status == "200 OK"
    assert Job().load(job["_id"], force=True)["status"] == 3
    assert _session(ses)["status"] == "cancelled"
    assert _item(a)["status"] == "cancelled"


def _foreign_job_session(admin_user):
    """Sessione copiata prima del fix: il suo job appartiene a un'altra sessione."""
    ses, (a, b, c) = _make_session(admin_user)
    other, _ = _make_session(admin_user, root_name="DS-other")
    job = Job().createJob(title="t", type="diadema", user=admin_user,
                          otherFields={"sessionFolderId": str(other["_id"]), "tool": TOOL})
    Job().update({"_id": job["_id"]}, {"$set": {"status": 2}})
    Folder().update({"_id": ses["_id"]}, {"$set": {
        f"diadema.{TOOL}.status": "running", f"diadema.{TOOL}.job_id": str(job["_id"])}})
    _set_item(a, "running")
    _set_item(b, "completed")
    return ses, (a, b, c), job


def test_cancel_with_foreign_job_closes_only_local_session(
        server, fsAssetstore, admin_user):
    ses, (a, b, c), job = _foreign_job_session(admin_user)
    resp = _post(server, admin_user, ses, "cancel")
    assert resp.status == "200 OK", resp.json
    assert Job().load(job["_id"], force=True)["status"] == 2
    assert _session(ses)["status"] == "cancelled"
    assert _item(a)["status"] == "cancelled"
    assert _item(b)["status"] == "completed"


def test_cancel_on_cancelling_session_with_foreign_job_closes_it(
        server, fsAssetstore, admin_user):
    """Copia ereditata in 'cancelling': senza chiusura locale resterebbe bloccata."""
    ses, (a, b, c), job = _foreign_job_session(admin_user)
    Folder().update({"_id": ses["_id"]}, {"$set": {f"diadema.{TOOL}.status": "cancelling"}})
    _set_item(a, "cancelling")
    assert _post(server, admin_user, ses, "cancel").status == "200 OK"
    assert Job().load(job["_id"], force=True)["status"] == 2
    assert _session(ses)["status"] == "cancelled"
    assert _item(a)["status"] == "cancelled"


def test_reset_with_foreign_job_does_not_touch_the_job(server, fsAssetstore, admin_user):
    ses, (a, b, c), job = _foreign_job_session(admin_user)
    assert _post(server, admin_user, ses, "reset").status == "200 OK"
    assert Job().load(job["_id"], force=True)["status"] == 2
    assert _session(ses)["status"] == "cancelled"


# ── Dispatch fallito: gli item tornano liberi ────────────────────────────────


@pytest.fixture
def failing_dispatch(monkeypatch):
    from girder_diadema_pipeline import tasks

    def _boom(*a, **kw):
        raise RuntimeError("broker non raggiungibile")

    for name in ("run_mriqc_task", "run_freesurfer_task", "run_lstai_task"):
        monkeypatch.setattr(getattr(tasks, name), "apply_async", _boom)


def test_failed_dispatch_releases_session_items(
        server, fsAssetstore, admin_user, failing_dispatch):
    ses, items = _make_session(admin_user)
    resp = _post(server, admin_user, ses, "run", exception=True)
    assert resp.status != "200 OK"
    assert _session(ses)["status"] == "error"
    assert [_item(i).get("status") for i in items] == ["error"] * 3


def test_failed_dispatch_in_batch_releases_session_items(
        server, fsAssetstore, admin_user, failing_dispatch):
    ses, items = _make_session(admin_user)
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    resp = server.request(
        path=f"/diadema_pipeline/batch/run/{TOOL}", method="POST", user=admin_user,
        type="application/json",
        body=json.dumps({"rootFolderId": str(root["_id"]), "params": {},
                         "targets": [{"folderId": str(ses["_id"])}]}))
    assert resp.status == "200 OK", resp.json
    assert _session(ses)["status"] == "error"
    assert [_item(i).get("status") for i in items] == ["error"] * 3


# ── Run solo su cartelle sessione ────────────────────────────────────────────


@pytest.mark.parametrize("target", ["root", "anat"])
def test_run_on_non_session_folder_is_400_and_queues_nothing(
        server, fsAssetstore, admin_user, no_dispatch, target):
    ses, items = _make_session(admin_user)
    anat = Folder().findOne({"parentId": ses["_id"], "name": "anat"})
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    folder = root if target == "root" else anat
    resp = server.request(path=f"/diadema_pipeline/session/{folder['_id']}/run/{TOOL}",
                          method="POST", user=admin_user)
    assert resp.status == "400 Bad Request", resp.json
    assert [_item(i).get("status") for i in items] == [None] * 3
    assert "diadema" not in Folder().load(folder["_id"], force=True)
    assert no_dispatch == []


def test_batch_skips_non_session_target(server, fsAssetstore, admin_user, no_dispatch):
    ses, items = _make_session(admin_user)
    root = Folder().load(Folder().load(ses["parentId"], force=True)["parentId"], force=True)
    resp = server.request(
        path=f"/diadema_pipeline/batch/run/{TOOL}", method="POST", user=admin_user,
        type="application/json",
        body=json.dumps({"rootFolderId": str(root["_id"]), "params": {},
                         "targets": [{"folderId": str(root["_id"])}]}))
    assert resp.status == "200 OK", resp.json
    assert [_item(i).get("status") for i in items] == [None] * 3
    assert "diadema" not in Folder().load(root["_id"], force=True)
    assert no_dispatch == []


# ── Cancel contro una sessione appena conclusa (race) ────────────────────────


def test_cancel_with_stale_document_does_not_overwrite_completed_session(
        server, fsAssetstore, admin_user):
    from girder_diadema_pipeline.rest import _cancel_session_job

    ses, (a, b, c) = _make_session(admin_user)
    job = Job().createJob(title="t", type="diadema", user=admin_user)
    Job().update({"_id": job["_id"]}, {"$set": {"status": 2}})
    Folder().update({"_id": ses["_id"]}, {"$set": {
        f"diadema.{TOOL}.status": "running", f"diadema.{TOOL}.job_id": str(job["_id"])}})
    _set_item(a, "running")
    stale = Folder().load(ses["_id"], force=True)
    _set_session(ses, "completed")  # il worker chiude la sessione dopo il load

    ok, _detail, code = _cancel_session_job(stale, TOOL)
    assert ok is False and code == 409
    assert _session(ses)["status"] == "completed"
    assert _item(a)["status"] == "running"
    assert Job().load(job["_id"], force=True)["status"] == 2
