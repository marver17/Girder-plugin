"""
Test F1.c1 (passo 4): passaggio del dispatch MRIQC (run di sessione e batch) da Celery a un job
`girder_jobs` con handler `diadema_pull` (design F1.c, sezioni 1, 2, 3 ultimo punto, 7).
Descrivono il comportamento CORRETTO: sul codice attuale falliscono (il dispatch usa ancora Celery).

Numeri = sezione 7 del design:
  1 job pull creato dalla run, 2 niente output_base_dir/keep_work_dir nei kwargs, 3 modality /
  selectedFileIds / participantLabel, 4 sessione senza input -> 400 e sessione intatta,
  5 derivativesRootId non scrivibile -> 403 prima del claim, 6 freesurfer/lstai ancora Celery,
  7 batch -> N job pull, 8 il claim restituisce i kwargs del job, 20 PUT processing mriqc -> 403.

Decisioni successive al design:
  - kwargs["inputs"] contiene SOLO le modalita' che MRIQC gestisce (T1w, T2w, bold, dwi); FLAIR,
    PDw, T2star e asl non sono input e non vengono messi in `queued`;
  - POST /job/:id/results rifiuta (400, niente scritto) item che non sono fra gli input del job;
  - i kwargs si costruiscono PRIMA del claim: se falliscono la sessione resta com'era.

Solo dati sintetici (sub-001/ses-01, file link senza byte).
"""

import json
import os

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("diadema_pipeline"),
]

from girder.constants import AccessType
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.token import Token
from girder.models.user import User
from girder_jobs.models.job import Job

# fixture (incluse le autouse) e helper dei test precedenti
from .test_batch import _make_dataset, _pull_jobs, _run_batch, no_dispatch  # noqa: F401
from .test_pull_dispatch import _item_status, _sess  # noqa: F401
from .test_pull_jobs import (  # noqa: F401
    QUEUED,
    _claim,
    _key_token,
    _reload,
    _worker_api_url,
    admin_user,
    outsider,
    owner,
    worker,
    worker2,
)
from .test_pull_results import _results, _routed, _state  # noqa: F401

DATA_ROOT = os.environ.get("DIADEMA_DATA_ROOT", "/data/diadema")

# modalita' -> (datatype BIDS, nome item). Le prime quattro sono quelle gestite da MRIQC.
_ITEMS = {
    "T1w": ("anat", "sub-001_ses-01_T1w.nii.gz"),
    "T2w": ("anat", "sub-001_ses-01_T2w.nii.gz"),
    "bold": ("func", "sub-001_ses-01_task-rest_bold.nii.gz"),
    "dwi": ("dwi", "sub-001_ses-01_dwi.nii.gz"),
    "FLAIR": ("anat", "sub-001_ses-01_FLAIR.nii.gz"),
    "PDw": ("anat", "sub-001_ses-01_PDw.nii.gz"),
    "T2star": ("anat", "sub-001_ses-01_T2star.nii.gz"),
    "asl": ("perf", "sub-001_ses-01_asl.nii.gz"),
}
HANDLED = ("T1w", "T2w", "bold", "dwi")
NOT_HANDLED = ("FLAIR", "PDw", "T2star", "asl")


@pytest.fixture(autouse=True)
def _assetstore(fsAssetstore):
    """Assetstore filesystem come nei test dei risultati (nessun byte viene letto qui)."""


# ── helper ───────────────────────────────────────────────────────────────────


def _add_item(parent, owner, name, with_file=True):
    item = Item().createItem(name, owner, parent)
    f = None
    if with_file:
        f = File().createLinkFile(name, item, "item", "http://example.invalid/x", owner)
    return item, f


def _make_session(owner, mods=tuple(_ITEMS), subject="sub-001"):
    """sub/ses-01 con un item NIfTI (e il suo file) per modalita'; ritorna (cartella, {mod: (item, file)})."""
    _make_dataset(owner, subjects=(subject,), sessions=("ses-01",), with_nifti=False)
    ses = Folder().findOne({"name": "ses-01"})
    out = {}
    for mod in mods:
        datatype, name = _ITEMS[mod]
        parent = Folder().createFolder(
            ses, datatype, parentType="folder", creator=owner, reuseExisting=True
        )
        out[mod] = _add_item(parent, owner, name)
    return ses, out


@pytest.fixture
def mri_session(server, owner):
    return _make_session(owner)


def _run(server, user, folder, tool="mriqc", **params):
    return server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/run/{tool}",
        method="POST",
        user=user,
        params={k: (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in params.items()},
        exception=True,  # un 500 diventa una risposta da asserire, non un'eccezione del client
    )


def _decoded(job):
    """Il documento grezzo tiene `kwargs` come stringa JSON (girder_jobs): qui lo si decodifica."""
    job = dict(job)
    if isinstance(job.get("kwargs"), str):
        job["kwargs"] = json.loads(job["kwargs"])
    return job


def _only_job():
    jobs = list(Job().find({}))
    assert len(jobs) == 1
    return _decoded(jobs[0])


def _inputs(files, mods):
    """`inputs` attesi: ordinati per item_id, le 4 chiavi del design e lo `stem` BIDS."""
    rows = [
        {
            "item_id": str(files[m][0]["_id"]),
            "file_id": str(files[m][1]["_id"]),
            "modality": m,
            "datatype": _ITEMS[m][0],
            "stem": _ITEMS[m][1].removesuffix(".nii.gz"),  # nome BIDS originale (entita' conservate)
        }
        for m in mods
    ]
    return sorted(rows, key=lambda r: r["item_id"])


def _diadema(folder):
    return Folder().load(folder["_id"], force=True).get("diadema")


def _claim_job(server, worker):
    body = _claim(server, _key_token(worker)).json
    assert body["job"] is not None
    return body


# ── 1: run di sessione -> job pull ───────────────────────────────────────────


def test_run_creates_pull_job(server, owner, mri_session, no_dispatch):
    """1: un job diadema_pull QUEUED con i campi e i kwargs del design; nessun Celery."""
    folder, files = mri_session
    resp = _run(server, owner, folder)
    assert resp.status == "200 OK", resp.json
    job = _only_job()

    assert resp.json == {
        "job_id": str(job["_id"]),
        "session_folder_id": str(folder["_id"]),
        "tool": "mriqc",
        "status": "queued",
    }
    assert job["handler"] == "diadema_pull"
    assert job["type"] == "diadema_mriqc"
    assert job["status"] == QUEUED
    assert job["userId"] == owner["_id"]
    assert job["public"] is False
    assert job["diademaCaps"] == ["mriqc"]
    assert job["sessionFolderId"] == str(folder["_id"])
    assert job["tool"] == "mriqc"
    # etichette BIDS nel titolo (F1.g): il job e' privato, lo vedono proprietario e admin
    assert job["title"] == "DIADEMA MRI QC – sub-001 / ses-01"
    assert job["meta"] == {"session": f"#folder/{folder['_id']}"}

    kwargs = job["kwargs"]
    assert set(kwargs) == {"tool_id", "participant_label", "session_label", "inputs", "timeout",
                            "embed_report_figures"}
    assert kwargs["tool_id"] == "mriqc"
    assert kwargs["participant_label"] == "001"
    assert kwargs["session_label"] == "01"
    assert kwargs["inputs"] == _inputs(files, HANDLED)
    assert isinstance(kwargs["timeout"], int) and 0 < kwargs["timeout"] < 24 * 3600

    # nessun token job registrato alla creazione, nessun jobInfoSpec, nessun task Celery
    assert "jobInfoSpec" not in job
    assert Token().find({"scope": f"jobs.job_{job['_id']}"}).count() == 0
    assert no_dispatch == []

    state = _sess(folder)
    assert state["status"] == "queued"
    assert state["job_id"] == str(job["_id"])
    for mod in HANDLED:
        assert _item_status(files[mod][0]) == "queued"


def test_only_mriqc_modalities_are_inputs_and_queued(server, owner, mri_session):
    """Input = solo T1w/T2w/bold/dwi; FLAIR, PDw, T2star, asl ne' input ne' `queued`."""
    folder, files = mri_session
    # item NIfTI con modalita' non riconosciuta: nemmeno questo e' un input
    anat = Folder().findOne({"name": "anat", "parentId": folder["_id"]})
    other, _ = _add_item(anat, owner, "sub-001_ses-01_scan.nii.gz")

    assert _run(server, owner, folder).status == "200 OK"

    inputs = _only_job()["kwargs"]["inputs"]
    assert {i["modality"] for i in inputs} == set(HANDLED)
    assert {i["item_id"] for i in inputs}.isdisjoint(
        {str(files[m][0]["_id"]) for m in NOT_HANDLED} | {str(other["_id"])}
    )
    for mod in NOT_HANDLED:
        assert _item_status(files[mod][0]) is None
    assert _item_status(other) is None


# ── 2: nessuna directory scelta dal client nei kwargs ───────────────────────


def test_output_dir_and_keep_work_dir_never_in_kwargs(server, owner, mri_session):
    """2: outputBaseDir + Setting + keepWorkDir non finiscono nei kwargs (il worker non scrive su disco)."""
    folder, _ = mri_session
    Setting().set("diadema.mriqc_output_dir", f"{DATA_ROOT}/mriqc-out")
    resp = _run(server, owner, folder, outputBaseDir=f"{DATA_ROOT}/custom", keepWorkDir=True)
    assert resp.status == "200 OK", resp.json

    kwargs = _only_job()["kwargs"]
    assert set(kwargs) == {"tool_id", "participant_label", "session_label", "inputs", "timeout",
                            "embed_report_figures"}
    assert DATA_ROOT not in json.dumps(kwargs)


# ── 3: modality / selectedFileIds / participantLabel ─────────────────────────


@pytest.mark.parametrize(
    "params, expected",
    [
        ({"modality": "bold"}, ("bold",)),
        ({"modality": "T1w"}, ("T1w",)),
        ({"selectedFileIds": ("T1w", "dwi")}, ("T1w", "dwi")),
        ({"modality": "bold", "selectedFileIds": ("T1w", "bold")}, ("bold",)),  # intersezione
    ],
)
def test_modality_and_selected_files_restrict_inputs(server, owner, mri_session, params, expected):
    """3: `modality` e `selectedFileIds` restringono gli input (selectedFileIds era ignorato dal task)."""
    folder, files = mri_session
    params = dict(params)
    if "selectedFileIds" in params:
        params["selectedFileIds"] = ",".join(str(files[m][1]["_id"]) for m in params["selectedFileIds"])
    assert _run(server, owner, folder, **params).status == "200 OK"

    assert _only_job()["kwargs"]["inputs"] == _inputs(files, expected)
    # solo gli item che MRIQC elaborera' passano a `queued`
    for mod in HANDLED:
        assert (_item_status(files[mod][0]) == "queued") == (mod in expected)


def test_participant_label_hint_overrides_folder(server, owner, mri_session):
    """3: participantLabel validato vince sull'etichetta dedotta dalla cartella sub-*."""
    folder, _ = mri_session
    assert _run(server, owner, folder, participantLabel="042").status == "200 OK"
    kwargs = _only_job()["kwargs"]
    assert kwargs["participant_label"] == "042"
    assert kwargs["session_label"] == "01"


@pytest.mark.parametrize("subject, label", [("sub-007", "007"), ("sub-A1", "A1")])
def test_participant_label_from_subject_folder(server, owner, subject, label):
    """3: senza suggerimento l'etichetta e' quella dell'antenato sub-*."""
    folder, _ = _make_session(owner, mods=("T1w",), subject=subject)
    assert _run(server, owner, folder).status == "200 OK"
    assert _only_job()["kwargs"]["participant_label"] == label


def test_participant_label_defaults_to_001_without_subject_folder(server, owner):
    """3: nessun antenato sub-* e nessun suggerimento -> "001" (regola di _helpers)."""
    # radice dataset implicita necessaria al lancio (dataset_description.json nell'antenato)
    ds = Folder().createFolder(owner, "ds", parentType="user", creator=owner)
    Item().createItem("dataset_description.json", owner, ds)
    ses = Folder().createFolder(ds, "ses-02", parentType="folder", creator=owner)
    _add_item(ses, owner, "x_T1w.nii.gz")
    assert _run(server, owner, ses).status == "200 OK"
    kwargs = _only_job()["kwargs"]
    assert kwargs["participant_label"] == "001"
    assert kwargs["session_label"] == "02"


# ── 4: nessun input -> 400, sessione intatta (kwargs costruiti PRIMA del claim) ──


def _no_input_empty(owner):
    _make_dataset(owner, subjects=("sub-001",), sessions=("ses-01",), with_nifti=False)
    return Folder().findOne({"name": "ses-01"})


def _no_input_unhandled(owner):
    return _make_session(owner, mods=NOT_HANDLED)[0]


def _no_input_without_file(owner):
    folder = _no_input_empty(owner)
    _add_item(folder, owner, "sub-001_ses-01_T1w.nii.gz", with_file=False)
    return folder


def _no_input_unrecognized(owner):
    folder = _no_input_empty(owner)
    _add_item(folder, owner, "scan.nii.gz")
    return folder


@pytest.mark.parametrize(
    "build",
    [_no_input_empty, _no_input_unhandled, _no_input_without_file, _no_input_unrecognized],
    ids=["vuota", "solo-modalita-non-gestite", "item-senza-file", "modalita-non-riconosciuta"],
)
def test_session_without_inputs_is_400_and_untouched(server, owner, no_dispatch, build):
    """4: nessun input MRIQC -> 400; niente claim (nessun `queued` bloccato), niente job."""
    folder = build(owner)
    items_before = {i["_id"]: i.get("diadema") for i in Item().find()}

    resp = _run(server, owner, folder)
    assert resp.status == "400 Bad Request", resp.json

    assert _diadema(folder) is None
    assert {i["_id"]: i.get("diadema") for i in Item().find()} == items_before
    assert Job().find({}).count() == 0
    assert no_dispatch == []

    # nessun 409 "per sempre": aggiunto un input valido la run parte
    _add_item(folder, owner, "sub-001_ses-01_T2w.nii.gz")  # nome diverso: Girder rinomina i duplicati
    assert _run(server, owner, folder).status == "200 OK"


def test_kwargs_failure_leaves_session_untouched(server, owner, mri_session, monkeypatch):
    """4: un errore nella costruzione dei kwargs avviene prima del claim: sessione com'era."""
    from girder_diadema_pipeline import rest

    def _boom(*a, **k):
        raise RuntimeError("kwargs non costruibili")

    monkeypatch.setattr(rest, "_build_session_task_kwargs", _boom)
    folder, files = mri_session

    resp = _run(server, owner, folder)
    assert resp.status.startswith("500")
    assert _diadema(folder) is None
    assert _item_status(files["T1w"][0]) is None
    assert Job().find({}).count() == 0


def test_batch_target_without_inputs_is_skipped_with_message(server, owner, no_dispatch):
    """4/7: nel batch un target senza input si salta con messaggio, intatto; gli altri partono."""
    root = _make_dataset(owner, subjects=("sub-001", "sub-002"), with_files=True)
    sub = {n: Folder().findOne({"name": n}) for n in ("sub-001", "sub-002")}
    good, bad = (Folder().findOne({"name": "ses-01", "parentId": sub[n]["_id"]})
                 for n in ("sub-001", "sub-002"))
    # sub-002 resta con un item NIfTI ma senza file: nessun input per MRIQC
    for f in File().find({"name": "sub-002_ses-01_T1w.nii.gz"}):
        File().remove(f)

    resp = _run_batch(
        server, owner, "mriqc", root,
        [{"folderId": str(bad["_id"])}, {"folderId": str(good["_id"])}],
    )
    assert resp.status == "200 OK", resp.json
    assert (resp.json["queued"], resp.json["skipped"], resp.json["failed"]) == (1, 1, 0)
    entry = next(t for t in resp.json["targets"] if t["folderId"] == str(bad["_id"]))
    assert entry["dispatch"] == "skipped" and entry["message"]
    assert _diadema(bad) is None
    assert len(_pull_jobs()) == 1
    assert no_dispatch == []


def test_batch_kwargs_failure_leaves_target_untouched(server, owner, monkeypatch):
    """4: kwargs che esplodono nel batch -> target non lanciato e non lasciato in queued/error."""
    from girder_diadema_pipeline import rest

    def _boom(*a, **k):
        raise RuntimeError("kwargs non costruibili")

    monkeypatch.setattr(rest, "_build_session_task_kwargs", _boom)
    root = _make_dataset(owner, subjects=("sub-001",), with_files=True)
    folder = Folder().findOne({"name": "ses-01"})

    resp = _run_batch(server, owner, "mriqc", root, [{"folderId": str(folder["_id"])}])
    assert resp.status == "200 OK", resp.json
    assert resp.json["queued"] == 0
    assert _diadema(folder) is None
    assert Job().find({}).count() == 0


# ── 5: derivativesRootId non scrivibile -> 403 prima del claim ──────────────


@pytest.mark.parametrize("level", [None, AccessType.READ], ids=["nessun-accesso", "solo-READ"])
def test_unwritable_derivatives_root_is_403_before_claim(server, owner, outsider, mri_session, level):
    """5: l'utente senza WRITE sulla radice dei derivati riceve 403; sessione intatta, nessun job."""
    folder, files = mri_session
    # il primo utente creato e' admin: per un admin WRITE e' sempre vero
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    root = Folder().createFolder(outsider, "deriv-altrui", parentType="user", creator=outsider)
    if level is not None:
        Folder().setUserAccess(root, owner, level, save=True)

    resp = _run(server, owner, folder, derivativesRootId=str(root["_id"]))
    assert resp.status == "403 Forbidden", resp.json
    assert _diadema(folder) is None
    assert _item_status(files["T1w"][0]) is None
    assert Job().find({}).count() == 0


def test_unwritable_derivatives_root_rejects_whole_batch(server, owner, outsider, no_dispatch):
    """5: stessa validazione nel batch (parametri comuni): 403 e nessun job."""
    root = _make_dataset(owner, subjects=("sub-001",), with_files=True)
    folder = Folder().findOne({"name": "ses-01"})
    # il primo utente creato e' admin: per un admin WRITE e' sempre vero
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    other = Folder().createFolder(outsider, "deriv-altrui", parentType="user", creator=outsider)

    resp = _run_batch(
        server, owner, "mriqc", root, [{"folderId": str(folder["_id"])}],
        params={"derivativesRootId": str(other["_id"])},
    )
    assert resp.status == "403 Forbidden", resp.json
    assert _diadema(folder) is None
    assert Job().find({}).count() == 0


def test_writable_derivatives_root_is_kept_on_job_only(server, owner, mri_session):
    """5/2: la radice valida va sul job (`diademaDerivativesRootId`), mai nei kwargs; assente -> None."""
    folder, _ = mri_session
    root = Folder().createFolder(owner, "deriv-mia", parentType="user", creator=owner)
    assert _run(server, owner, folder, derivativesRootId=str(root["_id"])).status == "200 OK"
    job = _only_job()
    assert job["diademaDerivativesRootId"] == str(root["_id"])
    assert str(root["_id"]) not in json.dumps(job["kwargs"])


def test_derivatives_root_absent_is_none_on_job(server, owner, mri_session):
    folder, _ = mri_session
    assert _run(server, owner, folder).status == "200 OK"
    job = _only_job()
    assert job["handler"] == "diadema_pull"  # senza questo il test passerebbe anche su un job Celery
    assert job.get("diademaDerivativesRootId") is None


# ── 6: freesurfer e lstai restano su Celery (regressione) ───────────────────


@pytest.mark.parametrize("tool, queue", [("freesurfer", "freesurfer"), ("lstai", "lstai")])
def test_freesurfer_and_lstai_still_use_celery(server, owner, mri_session, no_dispatch, tool, queue):
    """6: nessun job pull; un task Celery sulla coda del tool, con job e job_id come prima."""
    folder, _ = mri_session
    resp = _run(server, owner, folder, tool=tool)
    assert resp.status == "200 OK", resp.json

    assert [c["queue"] for c in no_dispatch] == [queue]
    assert resp.json["celery_task_id"]
    assert _pull_jobs() == []
    job = Job().load(resp.json["job_id"], force=True)
    assert job.get("handler") != "diadema_pull"
    assert (_diadema(folder)[tool]["status"], _diadema(folder)[tool]["job_id"]) == (
        "queued", resp.json["job_id"],
    )


# ── 7: batch -> N job pull ───────────────────────────────────────────────────


def test_batch_creates_one_pull_job_per_session(server, owner, no_dispatch):
    """7: N target -> N job pull con i kwargs della propria sessione; nessun Celery."""
    root = _make_dataset(owner, subjects=("sub-001", "sub-002"), with_files=True)
    folders = {
        Folder().load(f["parentId"], force=True)["name"]: f for f in Folder().find({"name": "ses-01"})
    }
    resp = _run_batch(
        server, owner, "mriqc", root, [{"folderId": str(f["_id"])} for f in folders.values()]
    )
    assert resp.status == "200 OK", resp.json
    assert (resp.json["queued"], resp.json["skipped"], resp.json["failed"]) == (2, 0, 0)
    assert no_dispatch == []

    jobs = {j["sessionFolderId"]: _decoded(j) for j in _pull_jobs()}
    assert len(jobs) == 2
    for sub, label in (("sub-001", "001"), ("sub-002", "002")):
        folder = folders[sub]
        job = jobs[str(folder["_id"])]
        assert job["status"] == QUEUED and job["userId"] == owner["_id"]
        assert job["diademaBatchId"] == resp.json["batch_id"]
        assert job["kwargs"]["participant_label"] == label
        assert job["kwargs"]["session_label"] == "01"
        # gli input sono quelli della sessione del job, non di un'altra
        [item] = list(Item().find({"name": f"{sub}_ses-01_T1w.nii.gz"}))
        [f] = list(File().find({"itemId": item["_id"]}))
        assert job["kwargs"]["inputs"] == [{
            "item_id": str(item["_id"]), "file_id": str(f["_id"]),
            "modality": "T1w", "datatype": "anat", "stem": f"{sub}_ses-01_T1w",
        }]
        assert _sess(folder) == {"status": "queued", "job_id": str(job["_id"])}
        assert _item_status(item) == "queued"

    for t in resp.json["targets"]:
        assert t["dispatch"] == "queued"
        assert t["jobId"] == jobs[t["folderId"]]["_id"].__str__()
        assert t["celeryTaskId"] is None


# ── 8: il claim restituisce i kwargs del job ────────────────────────────────


def test_claim_returns_the_job_kwargs(server, owner, worker, mri_session):
    """8: il worker riceve nel claim esattamente i kwargs scritti dal dispatch; sessione -> running."""
    folder, files = mri_session
    assert _run(server, owner, folder).status == "200 OK"
    job = _only_job()

    body = _claim_job(server, worker)
    assert body["job"]["_id"] == str(job["_id"])
    assert body["job"]["kwargs"] == job["kwargs"]
    assert body["job"]["kwargs"]["inputs"] == _inputs(files, HANDLED)
    assert _sess(folder)["status"] == "running"
    assert _item_status(files["T1w"][0]) == "running"


# ── 20: PUT processing: mriqc 403, freesurfer 200 ───────────────────────────


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_processing_put_for_mriqc_is_403_and_changes_nothing(
    server, owner, admin_user, mri_session, who
):
    """20: lo stato MRIQC lo scrive solo il server: PUT item e sessione -> 403, nulla cambia."""
    folder, files = mri_session
    user = owner if who == "owner" else admin_user
    item = files["T1w"][0]

    resp = server.request(
        path=f"/diadema_pipeline/{item['_id']}/processing/mriqc",
        method="PUT", user=user, params={"data": json.dumps({"status": "running"})},
    )
    assert resp.status == "403 Forbidden"
    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/processing/mriqc",
        method="PUT", user=user, type="application/json",
        body=json.dumps({"status": "running"}),
    )
    assert resp.status == "403 Forbidden"

    assert Item().load(item["_id"], force=True).get("diadema") is None
    assert _diadema(folder) is None


def test_processing_put_for_freesurfer_still_200(server, owner, mri_session):
    """20: freesurfer (ancora Celery) continua a scrivere il proprio stato via PUT."""
    folder, files = mri_session
    item = files["T1w"][0]
    resp = server.request(
        path=f"/diadema_pipeline/{item['_id']}/processing/freesurfer",
        method="PUT", user=owner, params={"data": json.dumps({"status": "running"})},
    )
    assert resp.status == "200 OK"
    assert Item().load(item["_id"], force=True)["diadema"]["freesurfer"]["status"] == "running"

    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/processing/freesurfer",
        method="PUT", user=owner, type="application/json",
        body=json.dumps({"status": "error"}),
    )
    assert resp.status == "200 OK"
    assert _diadema(folder)["freesurfer"]["status"] == "error"


# ── nota di review 6: /results accetta solo gli item fra gli input del job ─


@pytest.mark.parametrize("extra", ["non-input", "misto"])
def test_results_for_non_input_item_is_400_and_writes_nothing(
    server, owner, worker, mri_session, extra
):
    """Item NIfTI della sessione ma non fra gli input del job (FLAIR): 400, niente scritto (atomico)."""
    folder, files = mri_session
    assert _run(server, owner, folder).status == "200 OK"
    body = _claim_job(server, worker)
    job = _only_job()
    assert str(files["FLAIR"][0]["_id"]) not in {i["item_id"] for i in job["kwargs"]["inputs"]}

    items = {str(files["FLAIR"][0]["_id"]): {"snr": 1}}
    if extra == "misto":
        items[str(files["T1w"][0]["_id"])] = {"snr": 2}  # input valido accanto a uno non valido
    before = _state()

    resp = _results(server, job["_id"], body["jobToken"], {"results": {"qc": 1}, "items": items})
    assert _routed(resp)
    assert resp.status == "400 Bad Request", resp.json
    assert _state() == before
    assert _sess(folder)["status"] == "running"


def test_results_for_input_items_completes_session(server, owner, worker, mri_session):
    """Controllo positivo: gli item input sono accettati (il 400 sopra non e' un altro errore)."""
    folder, files = mri_session
    assert _run(server, owner, folder).status == "200 OK"
    body = _claim_job(server, worker)
    job = _only_job()

    payload = {
        "results": {"qc": 1},
        "items": {i["item_id"]: {"snr": 1} for i in job["kwargs"]["inputs"]},
    }
    resp = _results(server, job["_id"], body["jobToken"], payload)
    assert resp.status == "200 OK", resp.json
    assert _sess(folder)["status"] == "completed"
    for mod in HANDLED:
        assert _item_status(files[mod][0]) == "completed"
    assert _item_status(files["FLAIR"][0]) is None


# ── revisione passo 4: PUT processing per job, radice al lancio, rollback, stati, timeout ──


def _bind_job(folder, job, status="running"):
    Folder().update(
        {"_id": folder["_id"]},
        {"$set": {"diadema.mriqc.status": status, "diadema.mriqc.job_id": str(job["_id"])}},
    )


def _put_session_processing(server, user, folder):
    return server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/processing/mriqc",
        method="PUT", user=user, type="application/json", body=json.dumps({"status": "running"}),
    )


def test_processing_put_allowed_for_inflight_celery_job(server, owner, mri_session):
    """Sessione con job_id di un job Celery (non pull): PUT item e sessione -> 200 come prima."""
    folder, files = mri_session
    celery = Job().createJob(title="t", type="diadema_mriqc", user=owner, handler="worker_handler")
    _bind_job(folder, celery)

    assert _put_session_processing(server, owner, folder).status == "200 OK"
    resp = server.request(
        path=f"/diadema_pipeline/{files['T1w'][0]['_id']}/processing/mriqc",
        method="PUT", user=owner, params={"data": json.dumps({"status": "running"})},
    )
    assert resp.status == "200 OK"


def test_processing_put_forbidden_for_pull_job(server, owner, mri_session):
    """Sessione con job_id di un job pull: PUT sessione e item -> 403."""
    from .test_pull_dispatch import _pull_job

    folder, files = mri_session
    _pull_job(owner, folder)

    assert _put_session_processing(server, owner, folder).status == "403 Forbidden"
    resp = server.request(
        path=f"/diadema_pipeline/{files['T1w'][0]['_id']}/processing/mriqc",
        method="PUT", user=owner, params={"data": json.dumps({"status": "running"})},
    )
    assert resp.status == "403 Forbidden"


def test_readonly_dataset_root_is_403_at_launch(server, owner, mri_session):
    """Sessione scrivibile sotto una radice dataset in sola lettura: 403 al lancio, nulla creato."""
    folder, files = mri_session
    root = Folder().findOne({"name": "BIDSDataset"})
    Folder().setUserAccess(root, owner, AccessType.READ, save=True)
    # il primo utente creato e' admin: per un admin WRITE e' sempre vero
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})

    resp = _run(server, owner, folder)

    assert resp.status == "403 Forbidden", resp.json
    assert _diadema(folder) is None
    assert _item_status(files["T1w"][0]) is None
    assert Job().find({}).count() == 0


def test_undeterminable_derivatives_root_is_400_at_launch(server, owner):
    """Nessun dataset_description.json ne' collection: 400 al lancio, sessione intatta."""
    ses = Folder().createFolder(owner, "ses-03", parentType="user", creator=owner)
    _add_item(ses, owner, "x_T1w.nii.gz")

    assert _run(server, owner, ses).status == "400 Bad Request"
    assert _diadema(ses) is None
    assert Job().find({}).count() == 0


def test_rollback_pull_false_uses_celery(server, owner, mri_session, no_dispatch, monkeypatch):
    """Con "pull": False MRIQC torna sul task Celery: coda diadema_mriqc, nessun job pull, PUT 200."""
    from girder_diadema_pipeline import rest

    monkeypatch.setitem(rest._TOOL_CONFIG["mriqc"], "pull", False)
    folder, files = mri_session

    resp = _run(server, owner, folder)
    assert resp.status == "200 OK", resp.json
    assert [c["queue"] for c in no_dispatch] == ["diadema_mriqc"]
    assert _pull_jobs() == []
    assert _put_session_processing(server, owner, folder).status == "200 OK"


def test_non_input_items_lose_stale_status(server, owner, mri_session):
    """Un NIfTI non input con un vecchio 'error' (es. Celery) viene ripulito al lancio."""
    folder, files = mri_session
    flair = files["FLAIR"][0]
    Item().update({"_id": flair["_id"]}, {"$set": {"diadema.mriqc.status": "error"}})

    assert _run(server, owner, folder).status == "200 OK"

    assert _item_status(flair) is None
    assert _item_status(files["T1w"][0]) == "queued"


@pytest.mark.parametrize("timeout", ["0", "-5", "abc", "1.5"])
def test_invalid_timeout_is_400(server, owner, mri_session, timeout):
    """timeout <= 0 o non intero -> 400, sessione intatta."""
    folder, _ = mri_session
    resp = _run(server, owner, folder, timeout=timeout)
    assert resp.status == "400 Bad Request", resp.json
    assert _diadema(folder) is None
    assert Job().find({}).count() == 0


# ── BIDS: radice del dataset ─────────────────────────────────────────────────


def test_run_without_bids_root_warns_but_launches(server, owner, mri_session, no_dispatch):
    """Senza dataset_description.json fra gli antenati il lancio parte, con un avviso nella risposta;
    con la radice BIDS nessun avviso."""
    from girder.models.collection import Collection

    folder, _ = mri_session
    resp = _run(server, owner, folder)
    assert resp.status == "200 OK" and "warnings" not in resp.json
    # derivati nel dataset della sessione: il report puo' incorporare le figure
    assert _only_job()["kwargs"]["embed_report_figures"] is True

    coll = Collection().createCollection("raw-no-bids", creator=owner, public=False)
    sub = Folder().createFolder(coll, "sub-002", parentType="collection", creator=owner)
    ses = Folder().createFolder(sub, "ses-01", parentType="folder", creator=owner)
    anat = Folder().createFolder(ses, "anat", parentType="folder", creator=owner)
    _add_item(anat, owner, "sub-002_ses-01_T1w.nii.gz")
    resp = _run(server, owner, ses)
    assert resp.status == "200 OK", resp.json
    (warning,) = resp.json["warnings"]
    assert "dataset_description.json" in warning and "raw-no-bids/derivatives" in warning
    job = _decoded(Job().load(resp.json["job_id"], force=True))
    assert job["kwargs"]["embed_report_figures"] is False  # fuori dal dataset: niente figure dei pazienti

    # batch: stesso avviso, una volta sola
    ses2 = Folder().createFolder(sub, "ses-02", parentType="folder", creator=owner)
    anat2 = Folder().createFolder(ses2, "anat", parentType="folder", creator=owner)
    _add_item(anat2, owner, "sub-002_ses-02_T1w.nii.gz")
    resp = _run_batch(server, owner, "mriqc", sub, [{"folderId": str(ses2["_id"])}])
    assert resp.status == "200 OK", resp.json
    assert resp.json["warnings"] == [warning.replace("ses-01", "ses-02")] or len(resp.json["warnings"]) == 1


def test_bold_without_task_gets_no_stem(server, owner, no_dispatch):
    """BIDS: un bold senza `task-` non e' un nome valido: niente stem, il worker lo ricostruisce."""
    folder, files = _make_session(owner, mods=("bold",))
    item, f = files["bold"]
    Item().update({"_id": item["_id"]}, {"$set": {"name": "sub-001_ses-01_run-1_bold.nii.gz"}})
    File().update({"_id": f["_id"]}, {"$set": {"name": "sub-001_ses-01_run-1_bold.nii.gz"}})
    assert _run(server, owner, folder).status == "200 OK"
    (inp,) = _only_job()["kwargs"]["inputs"]
    assert inp["modality"] == "bold" and "stem" not in inp
