"""QC S4: insieme di revisione da una batch col preset `qc` del manifest. Solo dati sintetici, nessun job lanciato."""

import io
import json
from pathlib import Path

import pytest
import yaml
from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.upload import Upload
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job
from pytest_girder.assertions import assertStatus

from girder_bids_hive.models.batch import DiademaBatch
from girder_bids_hive.settings import PluginSettings

pytestmark = pytest.mark.plugin("bids_hive")

MANIFESTS = Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests"


def _approve(*tools, drop_qc=False):
    out = {t: yaml.safe_load((MANIFESTS / f"{t}.yaml").read_text()) for t in tools}
    if drop_qc:
        for m in out.values():
            del m["qc"]
    Setting().set(PluginSettings.TOOL_MANIFESTS, out)


def _folder(parent, name, owner, parent_type="folder"):
    return Folder().createFolder(parent, name, parentType=parent_type, creator=owner, reuseExisting=True,
                                 public=False)


def _image(folder, owner, name):
    item = Item().createItem(name, owner, folder)
    Upload().uploadFromFile(io.BytesIO(b"x"), 1, name, parentType="item", parent=item, user=owner)
    return item


@pytest.fixture
def ds(admin, fsAssetstore):
    root = _folder(admin, "DS", admin, "user")
    Item().createItem("dataset_description.json", admin, root)
    return root


def _session(root, admin, sub, status=JobStatus.SUCCESS, roles=("flair",), modalities=None, **extra):
    """Sessione col suo job (finto): input per ruolo o per modalita'."""
    session = _folder(_folder(root, f"sub-{sub}", admin), "ses-01", admin)
    anat = _folder(session, "anat", admin)
    inputs = []
    for key in modalities or roles:
        suffix = key if modalities else {"flair": "FLAIR", "t1w": "T1w"}[key]
        item = _image(anat, admin, f"sub-{sub}_ses-01_{suffix}.nii.gz")
        inputs.append({"item_id": str(item["_id"]), **({"modality": key} if modalities else {"role": key})})
    job = Job().createJob(title="t", type="t", user=admin, handler="diadema_pull", kwargs={
        "participant_label": sub, "session_label": "01", "inputs": inputs, **extra})
    Job().update({"_id": job["_id"]}, {"$set": {"status": status}}, multi=False)
    return session, str(job["_id"]), inputs


def _batch(owner, root, tool, *targets):
    return str(DiademaBatch().createBatch(owner, tool, root, {}, [
        {"folderId": str(s["_id"]), "subjectLabel": "x", "sessionLabel": "y", "jobId": j,
         "dispatch": "queued" if j else "skipped"} for s, j, *_ in targets])["_id"])


def _create(server, user, batch, status=200, **params):
    resp = server.request(path="/bids_hive/qc", method="POST", user=user,
                          params={"source": "batch", "batchId": batch, "name": "QC", **params})
    assertStatus(resp, status)
    return resp.json


def _output(root, admin, pipeline, parts, name):
    folder = root
    for part in ("derivatives", pipeline, *parts):
        folder = _folder(folder, part, admin)
    return _image(folder, admin, name)


def _mask(root, admin, sub, pipeline="lstai-v1"):
    return _output(root, admin, pipeline, (f"sub-{sub}", "ses-01", "anat"),
                   f"sub-{sub}_ses-01_space-FLAIR_label-lesion_mask.nii.gz")


def test_roles_outputs_missing_reasons_and_stored(server, admin, ds):
    _approve("lstai")
    ok = _session(ds, admin, "01", variant="v1")
    mask = _mask(ds, admin, "01")
    no_output = _session(ds, admin, "02", variant="v1")
    _mask(ds, admin, "02", "lstai-altra")  # altra variante: non conta
    failed = _session(ds, admin, "03", JobStatus.ERROR, variant="v1")
    skipped = (_folder(_folder(ds, "sub-04", admin), "ses-01", admin), None)
    batch = _batch(admin, ds, "lstai", ok, no_output, failed, skipped)

    out = _create(server, admin, batch, dryRun=True)
    assert [(c["sub"], c["ses"], c["unit"]) for c in out["cases"]] == [("sub-01", "ses-01", "session")]
    assert [(la["role"], la["itemId"]) for la in out["cases"][0]["layers"]] == [
        ("base", ok[2][0]["item_id"]), ("labels", str(mask["_id"]))]
    assert [(m["sub"], m["reason"]) for m in out["missing"]] == [
        ("sub-02", "missing"), ("sub-03", "not_completed"), ("x", "not_run")]
    assert out["hidden"] == 0

    extra = [{"id": "false_lesion", "label": "Mine"}]
    created = _create(server, admin, batch, reasons=json.dumps(extra))
    qc = server.request(path=f"/bids_hive/qc/{created['id']}", user=admin).json
    reasons = {r["id"]: r["label"] for r in qc["reasons"]}
    assert len(reasons) == len(qc["reasons"])
    assert (reasons["missed_lesion"], reasons["false_lesion"]) == ("Missed lesion", "Mine")
    case = server.request(path=f"/bids_hive/qc/{created['id']}/cases", user=admin).json
    assert [c["sub"] for c in case] == ["sub-01"]


def test_tree_paths_optional_and_predefined_reasons(server, admin, ds):
    _approve("freesurfer")
    target = _session(ds, admin, "01", roles=("t1w",), tree=True, variant="v1")
    for path in ("mri/T1.mgz", "mri/aparc+aseg.mgz", "surf/lh.white"):
        folder, name = path.split("/")
        _output(ds, admin, "freesurfer-v1", ("sub-01_ses-01", folder), name)
    batch = _batch(admin, ds, "freesurfer", target)
    out = _create(server, admin, batch, dryRun=True)
    assert [la["name"] for la in out["cases"][0]["layers"]] == ["T1.mgz", "aparc+aseg.mgz", "lh.white"]
    assert out["missing"] == []


def test_unit_image(server, admin, ds):
    _approve("mriqc")
    target = _session(ds, admin, "01", modalities=("T1w", "T2w"))
    out = _create(server, admin, _batch(admin, ds, "mriqc", target), dryRun=True)
    assert [(c["unit"], [la["itemId"] for la in c["layers"]]) for c in out["cases"]] == [
        ("image", [i["item_id"]]) for i in target[2]]


def test_no_manifest_or_no_qc(server, admin, ds):
    batch = _batch(admin, ds, "lstai", _session(ds, admin, "01"))
    assert "qc block" in _create(server, admin, batch, 400, dryRun=True)["message"]
    _approve("lstai", drop_qc=True)
    assert "qc block" in _create(server, admin, batch, 400, dryRun=True)["message"]
    _create(server, admin, "", 400, dryRun=True)


def test_permissions(server, admin, user, ds):
    _approve("lstai")
    targets = [_session(ds, admin, s, variant="v1") for s in ("01", "02")]
    for s in ("01", "02"):
        _mask(ds, admin, s)
    admins = _batch(admin, ds, "lstai", *targets)
    _create(server, None, admins, 401, dryRun=True)
    _create(server, user, admins, 403, dryRun=True)  # batch altrui

    creator = User().createUser("launcher", "password", "L", "L", "l@example.com")
    mine = _batch(creator, ds, "lstai", *targets)
    for folder in Folder().find({}):
        Folder().setUserAccess(folder, creator, AccessType.READ, save=True)
    Folder().setUserAccess(Folder().load(targets[1][0]["_id"], force=True), creator, None, save=True)
    out = _create(server, creator, mine, dryRun=True)
    assert [c["sub"] for c in out["cases"]] == ["sub-01"]
    assert (out["hidden"], out["missing"]) == (1, [])
    assert "sub-02" not in json.dumps(out)


def test_skipped_targets_use_the_batch_job_not_the_folder_state(server, admin, ds):
    _approve("lstai")
    done, job_id, _ = _session(ds, admin, "05", variant="v1")
    _mask(ds, admin, "05")
    # ultimo run della sessione: un'altra variante; lo stato della cartella non deve contare
    _, later, _ = _session(ds, admin, "05", variant="altra")
    Folder().update({"_id": done["_id"]}, {"$set": {"diadema.lstai": {"status": "completed", "job_id": later}}})
    copied, foreign, _ = _session(ds, admin, "07", variant="v1")
    Job().update({"_id": Job().load(foreign, force=True)["_id"]}, {"$set": {"sessionFolderId": "f" * 24}})

    def skipped(folder, jid):
        return {"folderId": str(folder["_id"]), "subjectLabel": "x", "sessionLabel": "y", "jobId": None,
                "dispatch": "skipped", "existing": {"files": 1, "modified": 0, "jobs": [{"jobId": jid}]}}

    batch = str(DiademaBatch().createBatch(admin, "lstai", ds, {}, [
        skipped(done, job_id), skipped(done, job_id),  # stessa sessione due volte
        skipped(copied, foreign),                      # job di un'altra sessione (cartella copiata)
        {"folderId": "None", "jobId": None, "dispatch": "failed"}])["_id"])
    out = _create(server, admin, batch, dryRun=True)
    assert [c["sub"] for c in out["cases"]] == ["sub-05"]
    assert [m["reason"] for m in out["missing"]] == ["not_run"]
    assert out["hidden"] == 1  # folderId non valido: contato, non 400


def test_unreadable_outputs_are_not_exposed(server, admin, ds):
    _approve("lstai")
    target = _session(ds, admin, "01", variant="v1")
    mask = _mask(ds, admin, "01")
    creator = User().createUser("launcher", "password", "L", "L", "l@example.com")
    for folder in Folder().find({}):
        Folder().setUserAccess(folder, creator, AccessType.READ, save=True)
    Folder().setUserAccess(Folder().load(mask["folderId"], force=True), creator, None, save=True)
    out = _create(server, creator, _batch(creator, ds, "lstai", target), dryRun=True)
    assert out["cases"] == [] and [m["reason"] for m in out["missing"]] == ["missing"]
    assert str(mask["_id"]) not in json.dumps(out)
