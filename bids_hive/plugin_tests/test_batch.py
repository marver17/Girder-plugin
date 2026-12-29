"""
Test del lancio batch multi-soggetto DIADEMA
──────────────────────────────────────────────────────────────────────────────
Copre l'enumerazione dei target BIDS, il fan-out (una richiesta → N task) e lo
stato aggregato.

Esecuzione:
    pytest bids_hive/plugin_tests/test_batch.py -v
──────────────────────────────────────────────────────────────────────────────
"""

import json
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.plugin("bids_hive")
from bson import ObjectId
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive.manifest import digest
from girder_bids_hive.settings import PluginSettings

MANIFESTS = Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests"


@pytest.fixture
def admin_user(admin):
    return admin


@pytest.fixture
def user(user):
    return user


# ── Helper: alberatura BIDS di prova ─────────────────────────────────────────


def _make_dataset(owner, subjects=("sub-001", "sub-002"), sessions=("ses-01",),
                  with_nifti=True, with_files=False):
    """Crea dataset_root/sub-XXX/ses-YY/<file>.nii.gz e ritorna la radice.

    `with_nifti=False` produce sessioni vuote, che non devono comparire fra i
    target: una ses-XX senza dati non ha nulla su cui far girare una pipeline.
    `sessions=()` produce un dataset senza sessioni: sub-XXX/anat/<sub>_T1w.nii.gz (con sidecar se `with_files`).
    `with_files=True` aggancia a ogni item un file NIfTI (link, nessun byte): MRIQC (consegna
    pull) costruisce gli input dai file, quindi un item senza file non e' un input valido.
    """
    root = Folder().createFolder(
        owner, "BIDSDataset", parentType="user", creator=owner, reuseExisting=True
    )
    Item().createItem("dataset_description.json", owner, root, reuseExisting=True)

    for sub in subjects:
        sub_folder = Folder().createFolder(
            root, sub, parentType="folder", creator=owner, reuseExisting=True
        )
        for ses in sessions or (None,):
            unit = Folder().createFolder(
                sub_folder, ses, parentType="folder", creator=owner, reuseExisting=True
            ) if ses else sub_folder
            if with_nifti:
                anat = Folder().createFolder(
                    unit, "anat", parentType="folder",
                    creator=owner, reuseExisting=True,
                )
                stem = "_".join(filter(None, (sub, ses, "T1w")))
                item = Item().createItem(f"{stem}.nii.gz", owner, anat)
                if with_files:
                    names = (item["name"],) if ses else (item["name"], f"{stem}.json")
                    for name in names:
                        File().createLinkFile(name, item, "item", "http://example.invalid/x", owner)
    return root


def _set_status(folder_id, tool_id, status):
    Folder().update(
        {"_id": folder_id},
        {"$set": {f"diadema.{tool_id}.status": status}},
        multi=False,
    )


def _pull_jobs():
    """Job MRIQC consegnati col protocollo pull (non passano da Celery)."""
    return list(Job().find({"handler": "diadema_pull"}))


def approve(*tools):
    """Approva i manifest veri del worker: senza, FreeSurfer e LST-AI non si lanciano."""
    approved = {}
    for tool in tools:
        raw = yaml.safe_load((MANIFESTS / f"{tool}.yaml").read_text())
        approved[tool] = {**raw, "digest": digest(raw)}
    Setting().set(PluginSettings.TOOL_MANIFESTS, approved)


# ── batch/targets ─────────────────────────────────────────────────────────────


def test_batch_targets_lists_sessions(server, fsAssetstore, admin_user):
    """Elenca una riga per sessione, con soggetto e conteggio file."""
    root = _make_dataset(admin_user, subjects=("sub-001", "sub-002"),
                         sessions=("ses-01", "ses-02"))
    resp = server.request(
        path="/bids_hive/batch/targets",
        method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    )
    assert resp.status == "200 OK"
    targets = resp.json["targets"]
    assert len(targets) == 4
    assert resp.json["root"]["is_dataset_root"] is True
    # Ordinamento per (soggetto, sessione)
    assert [t["path"] for t in targets] == [
        "sub-001/ses-01", "sub-001/ses-02",
        "sub-002/ses-01", "sub-002/ses-02",
    ]
    assert all(t["nifti_count"] == 1 for t in targets)


def test_batch_targets_skips_empty_sessions(server, fsAssetstore, admin_user):
    """Una ses-XX senza item NIfTI non è un target valido."""
    root = _make_dataset(admin_user, subjects=("sub-001",), with_nifti=False)
    resp = server.request(
        path="/bids_hive/batch/targets",
        method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    )
    assert resp.status == "200 OK"
    assert resp.json["targets"] == []


def test_batch_targets_hides_other_users_data(server, fsAssetstore, admin_user, user):
    """Un utente senza permessi di scrittura non vede i target altrui."""
    root = _make_dataset(admin_user, subjects=("sub-001",))
    resp = server.request(
        path="/bids_hive/batch/targets",
        method="GET",
        user=user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    )
    # O 403 sulla radice, o lista vuota: in nessun caso i target altrui.
    if resp.status == "200 OK":
        assert resp.json["targets"] == []
    else:
        assert resp.status.startswith("403")


def test_batch_targets_unknown_tool(server, fsAssetstore, admin_user):
    root = _make_dataset(admin_user, subjects=("sub-001",))
    resp = server.request(
        path="/bids_hive/batch/targets",
        method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "nope"},
    )
    assert resp.status == "400 Bad Request"


# ── batch/run ─────────────────────────────────────────────────────────────────


def _run_batch(server, user, tool, root, targets, **extra):
    body = {"rootFolderId": str(root["_id"]), "targets": targets, "params": {}}
    body.update(extra)
    return server.request(
        path=f"/bids_hive/batch/run/{tool}",
        method="POST",
        user=user,
        type="application/json",
        body=json.dumps(body),
    )


def test_batch_run_requires_auth(server, fsAssetstore):
    resp = server.request(
        path="/bids_hive/batch/run/mriqc",
        method="POST",
        type="application/json",
        body=json.dumps({"rootFolderId": "x", "targets": [{"folderId": "y"}]}),
    )
    assert resp.status == "401 Unauthorized"


def test_batch_run_unsupported_tool(server, fsAssetstore, admin_user):
    root = _make_dataset(admin_user, subjects=("sub-001",))
    resp = _run_batch(server, admin_user, "nope", root, [{"folderId": "x"}])
    assert resp.status == "400 Bad Request"


def test_batch_run_empty_targets(server, fsAssetstore, admin_user):
    root = _make_dataset(admin_user, subjects=("sub-001",))
    resp = _run_batch(server, admin_user, "mriqc", root, [])
    assert resp.status == "400 Bad Request"


def test_batch_run_too_many_targets(server, fsAssetstore, admin_user):
    """Oltre il tetto per richiesta si rifiuta prima di accodare qualsiasi cosa."""
    from girder_bids_hive.rest import _MAX_BATCH_TARGETS

    root = _make_dataset(admin_user, subjects=("sub-001",))
    targets = [{"folderId": "507f1f77bcf86cd799439011"}] * (_MAX_BATCH_TARGETS + 1)
    resp = _run_batch(server, admin_user, "mriqc", root, targets)
    assert resp.status == "400 Bad Request"


def test_batch_run_fans_out(server, fsAssetstore, admin_user):
    """Una richiesta → N job pull , N folder in 'queued'."""
    root = _make_dataset(admin_user, subjects=("sub-001", "sub-002"), with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]
    targets = [{"folderId": t["folder_id"]} for t in listing]

    resp = _run_batch(server, admin_user, "mriqc", root, targets)
    assert resp.status == "200 OK"
    assert resp.json["queued"] == 2
    assert resp.json["skipped"] == 0
    assert resp.json["failed"] == 0

    # Un job pull per target
    job_ids = {str(j["_id"]) for j in _pull_jobs()}
    assert len(job_ids) == 2

    for t in listing:
        folder = Folder().load(t["folder_id"], force=True)
        assert folder["diadema"]["mriqc"]["status"] == "queued"
        assert folder["diadema"]["mriqc"]["job_id"] in job_ids


def test_batch_run_skips_active_and_continues(
    server, fsAssetstore, admin_user
):
    """Un target già in corso viene saltato senza abortire gli altri."""
    root = _make_dataset(admin_user, subjects=("sub-001", "sub-002"), with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]

    busy = listing[0]
    _set_status(Folder().load(busy["folder_id"], force=True)["_id"], "mriqc", "running")

    resp = _run_batch(
        server, admin_user, "mriqc", root,
        [{"folderId": t["folder_id"]} for t in listing],
    )
    assert resp.status == "200 OK"
    assert resp.json["queued"] == 1
    assert resp.json["skipped"] == 1
    assert len(_pull_jobs()) == 1

    skipped = [t for t in resp.json["targets"] if t["dispatch"] == "skipped"][0]
    assert skipped["folderId"] == busy["folder_id"]
    assert "already running" in skipped["message"]
    # Lo stato del target attivo non è stato toccato
    assert Folder().load(busy["folder_id"], force=True)["diadema"]["mriqc"]["status"] == "running"


def test_batch_run_skip_completed(server, fsAssetstore, admin_user):
    """skipCompleted salta i completati; force li rilancia comunque."""
    root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]
    targets = [{"folderId": t["folder_id"]} for t in listing]
    session = Folder().load(listing[0]["folder_id"], force=True)
    _set_status(session["_id"], "mriqc", "completed")
    # completata E con i risultati della variante richiesta
    cur = root
    for name in ("derivatives", "mriqc-done", "sub-001", "ses-01"):
        cur = Folder().createFolder(cur, name, creator=admin_user, reuseExisting=True)
    result = Item().createItem("sub-001_ses-01_T1w.json", admin_user, cur)
    File().createLinkFile("x.json", result, "item", "http://example.invalid/x", admin_user)

    resp = _run_batch(server, admin_user, "mriqc", root, targets, skipCompleted=True,
                      params={"variant": "done"})
    assert resp.json["skipped"] == 1
    assert resp.json["queued"] == 0
    assert len(_pull_jobs()) == 0

    resp = _run_batch(server, admin_user, "mriqc", root, targets,
                      skipCompleted=True, force=True, replace=True, params={"variant": "done"})
    assert resp.json["queued"] == 1
    assert len(_pull_jobs()) == 1


def test_batch_run_skips_unauthorized_target(
    server, fsAssetstore, admin_user, user
):
    """Un folderId fuori dal proprio perimetro viene saltato, non fa 403."""
    admin_root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    admin_targets = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(admin_root["_id"]), "toolId": "mriqc"},
    ).json["targets"]

    user_root = _make_dataset(user, subjects=("sub-009",), with_files=True)
    user_targets = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=user,
        params={"folderId": str(user_root["_id"]), "toolId": "mriqc"},
    ).json["targets"]

    resp = _run_batch(
        server, user, "mriqc", user_root,
        [{"folderId": user_targets[0]["folder_id"]},
         {"folderId": admin_targets[0]["folder_id"]}],
    )
    assert resp.status == "200 OK"
    assert resp.json["queued"] == 1
    assert resp.json["skipped"] == 1
    assert len(_pull_jobs()) == 1


def test_batch_run_validates_params_before_queueing(
    server, fsAssetstore, admin_user
):
    """Un parametro non valido rifiuta tutto: nessun batch parzialmente lanciato."""
    approve("freesurfer")
    root = _make_dataset(admin_user, subjects=("sub-001",))
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "freesurfer"},
    ).json["targets"]

    resp = _run_batch(
        server, admin_user, "freesurfer", root,
        [{"folderId": t["folder_id"]} for t in listing],
        params={"directive": "; rm -rf /"},
    )
    assert resp.status == "400 Bad Request"
    assert _pull_jobs() == []


def test_batch_run_coerces_string_params(
    server, fsAssetstore, admin_user
):
    """I valori JSON arrivano come stringhe dagli <input>: vanno coerciti.

    Senza coercizione _validate_threshold confronterebbe un float con una
    stringa (TypeError) e il job riceverebbe parametri non numerici.
    """
    approve("lstai")
    root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    anat = Folder().findOne({"name": "anat"})
    flair = Item().createItem("sub-001_ses-01_FLAIR.nii.gz", admin_user, anat)
    File().createLinkFile(flair["name"], flair, "item", "http://example.invalid/x", admin_user)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "lstai"},
    ).json["targets"]

    resp = _run_batch(
        server, admin_user, "lstai", root,
        [{"folderId": t["folder_id"]} for t in listing],
        params={"threshold": "0.4", "timeout": "900"},
    )
    assert resp.status == "200 OK"
    assert resp.json["queued"] == 1, resp.json
    kwargs = json.loads(_pull_jobs()[0]["kwargs"])
    assert kwargs["params"]["threshold"] == 0.4
    assert kwargs["timeout"] == 900


def test_batch_run_rejects_non_numeric_param(
    server, fsAssetstore, admin_user
):
    root = _make_dataset(admin_user, subjects=("sub-001",))
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]

    resp = _run_batch(
        server, admin_user, "mriqc", root,
        [{"folderId": t["folder_id"]} for t in listing],
        params={"timeout": "molto"},
    )
    assert resp.status == "400 Bad Request"


# ── batch/:id/status ──────────────────────────────────────────────────────────


def test_batch_status_aggregates(server, fsAssetstore, admin_user):
    """Il summary rispecchia gli stati correnti delle folder; done solo a fine corsa."""
    root = _make_dataset(admin_user, subjects=("sub-001", "sub-002"), with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]

    launched = _run_batch(
        server, admin_user, "mriqc", root,
        [{"folderId": t["folder_id"]} for t in listing],
    ).json
    batch_id = launched["batch_id"]

    def _status():
        resp = server.request(
            path=f"/bids_hive/batch/{batch_id}/status",
            method="GET", user=admin_user,
        )
        assert resp.status == "200 OK"
        return resp.json

    body = _status()
    assert body["summary"]["total"] == 2
    assert body["summary"]["queued"] == 2
    assert body["done"] is False

    _set_status(Folder().load(listing[0]["folder_id"], force=True)["_id"], "mriqc", "completed")
    job = next(t["jobId"] for t in launched["targets"] if t["folderId"] == listing[0]["folder_id"])
    assert _status()["summary"] == {"total": 2, "queued": 2}  # job rimesso in coda dopo i risultati (#98)
    Job().collection.update_one({"_id": ObjectId(job)}, {"$set": {"status": JobStatus.SUCCESS}})
    body = _status()
    assert body["summary"]["completed"] == 1
    assert body["done"] is False

    _set_status(Folder().load(listing[1]["folder_id"], force=True)["_id"], "mriqc", "error")
    body = _status()
    assert body["summary"]["error"] == 1
    assert body["done"] is True


def test_batch_status_denied_to_other_user(
    server, fsAssetstore, admin_user, user
):
    root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]
    batch_id = _run_batch(
        server, admin_user, "mriqc", root,
        [{"folderId": t["folder_id"]} for t in listing],
    ).json["batch_id"]

    resp = server.request(
        path=f"/bids_hive/batch/{batch_id}/status",
        method="GET", user=user,
    )
    assert resp.status.startswith("403")


# ── Non-regressione: la run di sessione singola resta invariata ──────────────


def test_session_run_still_returns_409_on_active_job(
    server, fsAssetstore, admin_user
):
    """Il refactor degli helper non deve aver cambiato il claim della run singola.

    Con input veri: i kwargs si costruiscono PRIMA del claim, quindi una sessione senza input
    darebbe 400 e non arriverebbe mai al controllo del 409.
    """
    root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET",
        user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]
    folder_id = listing[0]["folder_id"]
    _set_status(Folder().load(folder_id, force=True)["_id"], "mriqc", "running")

    resp = server.request(
        path=f"/bids_hive/session/{folder_id}/run/mriqc",
        method="POST", user=admin_user,
    )
    assert resp.status.startswith("409")


def test_batch_run_rejects_participant_label(server, fsAssetstore, admin_user):
    """Varrebbe per tutte le sessioni: ogni soggetto avrebbe lo stesso sub-XXX."""
    root = _make_dataset(admin_user, with_files=True)
    ses = list(Folder().find({"name": "ses-01"}))
    resp = _run_batch(server, admin_user, "mriqc", root, [{"folderId": str(s["_id"])} for s in ses],
                      params={"participantLabel": "001"})
    assert resp.status == "400 Bad Request" and "participantLabel" in resp.json["message"]
    assert _pull_jobs() == []


def test_derivatives_root_must_contain_the_session(server, fsAssetstore, admin_user):
    """La radice scelta e' la radice BIDS che contiene la sessione: un'altra cartella scrivibile e' 400
    (lancio di sessione) o target saltato (batch), anche un antenato senza dataset_description.json."""
    root = _make_dataset(admin_user, subjects=("sub-001", "sub-002"), with_files=True)
    sub1 = Folder().findOne({"parentId": root["_id"], "name": "sub-001"})
    sub2 = Folder().findOne({"parentId": root["_id"], "name": "sub-002"})
    ses2 = Folder().findOne({"parentId": sub2["_id"], "name": "ses-01"})

    def run(chosen):
        return server.request(path=f"/bids_hive/session/{ses2['_id']}/run/mriqc", method="POST",
                              user=admin_user, params={"derivativesRootId": str(chosen["_id"]), "dryRun": True})

    for wrong in (sub1, ses2, sub2):
        resp = run(wrong)
        assert resp.status == "400 Bad Request"
        assert "derivativesRootId must be" in resp.json["message"]
    assert run(root).status == "200 OK"

    resp = _run_batch(server, admin_user, "mriqc", root, [{"folderId": str(ses2["_id"])}],
                      params={"derivativesRootId": str(sub1["_id"])}, dryRun=True)
    assert "derivativesRootId must be" in resp.json["targets"][0]["message"]
    resp = _run_batch(server, admin_user, "mriqc", root, [{"folderId": str(ses2["_id"])}],
                      params={"derivativesRootId": str(root["_id"])}, dryRun=True)
    assert resp.json["targets"][0]["dispatch"] == "would_queue"
    assert _pull_jobs() == []


def test_batch_targets_skip_sourcedata_derivatives_and_code(server, admin_user):
    root = _make_dataset(admin_user, subjects=("sub-001",))
    for name in ("sourcedata", "derivatives", "code"):
        parent = Folder().createFolder(root, name, parentType="folder", creator=admin_user)
        for part in ("sub-009", "ses-01"):
            parent = Folder().createFolder(parent, part, parentType="folder", creator=admin_user)
        Item().createItem("sub-009_ses-01_T1w.nii.gz", admin_user, parent)
    resp = server.request(path="/bids_hive/batch/targets", user=admin_user,
                          params={"folderId": str(root["_id"]), "toolId": "mriqc"})
    assert [t["path"] for t in resp.json["targets"]] == ["sub-001/ses-01"]


def test_batch_cancel_leaves_later_runs_alone(server, fsAssetstore, admin_user):
    """Cancel batch annulla solo i job del batch: una sessione rilanciata dopo resta in coda."""
    root = _make_dataset(admin_user, with_files=True)
    listing = server.request(
        path="/bids_hive/batch/targets", method="GET", user=admin_user,
        params={"folderId": str(root["_id"]), "toolId": "mriqc"},
    ).json["targets"]
    batch = _run_batch(server, admin_user, "mriqc", root,
                       [{"folderId": t["folder_id"]} for t in listing]).json
    relaunched, untouched = batch["targets"]

    resp = server.request(path=f"/bids_hive/session/{relaunched['folderId']}/run/mriqc", method="POST",
                          user=admin_user, params={"force": True})
    assert resp.status == "200 OK", resp.json
    new_id = Folder().load(relaunched["folderId"], force=True)["diadema"]["mriqc"]["job_id"]
    assert new_id != relaunched["jobId"]
    before = Job().load(new_id, force=True)["status"]

    resp = server.request(path=f"/bids_hive/batch/{batch['batch_id']}/cancel", method="POST", user=admin_user)
    assert resp.status == "200 OK", resp.json
    assert resp.json["cancelled"] == 1
    assert resp.json["details"]["cancelled"] == [{"folderId": untouched["folderId"], "jobId": untouched["jobId"]}]
    assert resp.json["details"]["skipped"] == [
        {"folderId": relaunched["folderId"], "reason": "not part of this batch"}]
    assert Job().load(new_id, force=True)["status"] == before
    assert Folder().load(relaunched["folderId"], force=True)["diadema"]["mriqc"]["status"] == "queued"
    assert Folder().load(untouched["folderId"], force=True)["diadema"]["mriqc"]["status"] == "cancelled"


def test_cancel_does_not_touch_a_run_started_after_the_load(server, fsAssetstore, admin_user):
    """Rilancio fra il load della sessione e l'update condizionale: il run nuovo non viene segnato cancelled."""
    from girder_bids_hive.rest import _cancel_session_job

    root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    session = Folder().findOne({"name": "ses-01"})
    resp = _run_batch(server, admin_user, "mriqc", root, [{"folderId": str(session["_id"])}])
    old = Job().load(resp.json["targets"][0]["jobId"], force=True)
    Job().cancelJob(old)
    _set_status(session["_id"], "mriqc", "running")
    stale = Folder().load(session["_id"], force=True)
    Folder().update({"_id": session["_id"]}, {"$set": {"diadema.mriqc.job_id": "0" * 24}}, multi=False)

    assert _cancel_session_job(stale, "mriqc")[::2] == (False, 409)
    assert Folder().load(session["_id"], force=True)["diadema"]["mriqc"]["status"] == "running"


def test_batch_status_of_relaunched_sessions_follows_the_batch_job(server, fsAssetstore, admin_user):
    """Il batch vecchio non eredita lo stato del run nuovo: risulta done."""
    root = _make_dataset(admin_user, subjects=("sub-001",), with_files=True)
    session = Folder().findOne({"name": "ses-01"})
    target = [{"folderId": str(session["_id"])}]
    batch = _run_batch(server, admin_user, "mriqc", root, target).json
    busy = _run_batch(server, admin_user, "mriqc", root, target).json  # saltato: gia' in corso

    def status(batch_id):
        return server.request(path=f"/bids_hive/batch/{batch_id}/status", user=admin_user).json

    assert status(batch["batch_id"])["done"] is False
    assert status(busy["batch_id"])["done"] is True
    assert status(busy["batch_id"])["targets"][0]["status"] == "skipped"

    resp = server.request(path=f"/bids_hive/session/{session['_id']}/run/mriqc", method="POST",
                          user=admin_user, params={"force": True})
    assert resp.status == "200 OK", resp.json
    old = status(batch["batch_id"])
    assert old["targets"][0]["status"] == "cancelled"
    assert old["done"] is True


def test_batch_reads_the_common_ancestors_once(server, fsAssetstore, admin_user, monkeypatch):
    """#64: radice del dataset e manifest si leggono una volta per batch, non una per sessione."""
    subjects = ("sub-001", "sub-002", "sub-003")
    root = _make_dataset(admin_user, subjects=subjects, sessions=("ses-01",), with_files=True)
    targets = [{"folderId": str(f["_id"])} for f in Folder().find({"name": "ses-01"})]
    original, seen = Item.findOne, []

    def spy(self, query=None, *args, **kwargs):
        if query == {"folderId": root["_id"], "name": "dataset_description.json"}:
            seen.append(query)
        return original(self, query, *args, **kwargs)

    monkeypatch.setattr(Item, "findOne", spy)
    resp = _run_batch(server, admin_user, "mriqc", root, targets)
    assert resp.json["queued"] == 3 and len(seen) == 2  # una per "e la radice?", una per il DatasetType
