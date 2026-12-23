"""
Fedelta' al comando locale e storico dei job:
  - derivati: figure in sub-/figures/, config-*.toml in logs/;
  - kwargs: sidecar e file ereditati (principio di ereditarieta' BIDS);
  - piu' modalita' insieme;
  - force annulla il job precedente; 409 con il job_id;
  - storico dei job per cartella con READ, versione sul job;
  - analisi di gruppo MRIQC sul dataset.
Solo dati sintetici.
"""

import io
import json
from pathlib import Path

import pytest
import yaml
from girder.constants import AccessType
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.upload import Upload
from girder.models.user import User
from girder_jobs.models.job import Job

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder_bids_hive.manifest import digest, validate_manifest  # noqa: E402
from girder_bids_hive.settings import PluginSettings  # noqa: E402

from .test_pull_results import OCTET, _derivative, _running  # noqa: E402,F401
from .test_pull_dispatch import session  # noqa: E402,F401
from .test_pull_jobs import CANCELED, _claim, _key_token, _make_worker, outsider, owner, worker  # noqa: E402,F401
from .test_pull_switch import _assetstore, _decoded, _make_session, _only_job, _run, no_dispatch  # noqa: E402,F401

MANIFESTS = Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests"
CONFIG = "config-20261223-161920_f2e923e9-d8bc-42fd-ad51-9a21f7b131eb.toml"


def _approve(*tools):
    approved = {}
    for tool in tools:
        raw = yaml.safe_load((MANIFESTS / f"{tool}.yaml").read_text())
        approved[tool] = {**raw, "digest": digest(raw)}
    Setting().set(PluginSettings.TOOL_MANIFESTS, approved)


def _file(owner, folder, name, data=b"{}", item=None):
    item = item or Item().createItem(name, owner, folder, reuseExisting=True)
    return Upload().uploadFromFile(io.BytesIO(data), len(data), name, "item", item, owner)


def _sub(owner, parent, name):
    return Folder().createFolder(parent, name, parentType="folder", creator=owner, reuseExisting=True)


def test_manifest_di_gruppo_valido(server):
    m = validate_manifest(yaml.safe_load((MANIFESTS / "mriqc-group.yaml").read_text()))
    assert m["inputs"] == {"mode": "dataset", "layout": "bids", "exclude": [], "derivative": "mriqc"}


def test_figure_e_config_nel_layout_di_mriqc(server, owner, worker, session):
    folder, _ = session
    job, claim = _running(server, owner, worker, folder)
    name = "sub-001_ses-01_desc-zoomed_T1w.svg"
    r = _derivative(server, job["_id"], claim["jobToken"], name=name, datatype="figures", body=b"<svg/>")
    assert r.output_status.startswith(b"200"), r.json
    r = _derivative(server, job["_id"], claim["jobToken"], name=CONFIG, datatype="logs", body=b"[a]")
    assert r.output_status.startswith(b"200"), r.json
    mriqc = Folder().findOne({"name": "mriqc"})
    figures = Folder().findOne({"name": "figures"})
    assert Folder().load(figures["parentId"], force=True)["name"] == "sub-001"
    assert Item().findOne({"folderId": figures["_id"]})["name"] == name
    r = _derivative(server, job["_id"], claim["jobToken"], name="sub-001_ses-01_T1w+iqms.parquet", body=b"PAR1")
    assert r.output_status.startswith(b"200"), r.json
    logs = Folder().findOne({"parentId": mriqc["_id"], "name": "logs"})
    assert Item().findOne({"folderId": logs["_id"]})["name"] == CONFIG
    # il nome senza prefisso vale solo per il config di MRIQC
    r = _derivative(server, job["_id"], claim["jobToken"], name="altro.toml", datatype="logs", body=b"x")
    assert r.output_status.startswith(b"400")


def test_sidecar_ed_ereditati_nei_kwargs(server, owner):
    ses, items = _make_session(owner, mods=("T1w", "bold", "dwi"), subject="sub-001")
    subject = Folder().load(ses["parentId"], force=True)
    root = Folder().load(subject["parentId"], force=True)
    anat, func, dwi = (_sub(owner, ses, n) for n in ("anat", "func", "dwi"))
    ids = {
        "same_item": _file(owner, anat, "sub-001_ses-01_T1w.json", item=items["T1w"][0]),
        "sibling": _file(owner, func, "sub-001_ses-01_task-rest_bold.json"),
        "events": _file(owner, func, "sub-001_ses-01_task-rest_events.tsv", b"onset"),
        "bval": _file(owner, dwi, "sub-001_ses-01_dwi.bval", b"0"),
        "bvec": _file(owner, dwi, "sub-001_ses-01_dwi.bvec", b"0"),
        "root_task": _file(owner, root, "task-rest_bold.json"),
        "root_t1": _file(owner, root, "T1w.json"),
        "subject": _file(owner, subject, "sub-001_T1w.json"),
        "desc": Item().findOne({"folderId": root["_id"], "name": "dataset_description.json"}),
    }
    if not next(Item().childFiles(ids["desc"]), None):
        _file(owner, root, "dataset_description.json", b'{"Name": "x"}', item=ids["desc"])
    _file(owner, root, "task-other_bold.json")
    _file(owner, root, "T2w.json")
    assert _run(server, owner, ses).output_status.startswith(b"200")
    kwargs = _decoded(_only_job())["kwargs"]
    sidecars = {i["modality"]: sorted(s["ext"] for s in i.get("sidecars", [])) for i in kwargs["inputs"]}
    assert sidecars == {"T1w": [".json"], "bold": [".json", "_events.tsv"], "dwi": [".bval", ".bvec"]}
    assert sorted(a["path"] for a in kwargs["aux"]) == [
        "T1w.json", "dataset_description.json", "sub-001/sub-001_T1w.json", "task-rest_bold.json"]


def test_piu_modalita_insieme(server, owner):
    ses, _ = _make_session(owner, mods=("T1w", "T2w", "bold"))
    _approve("mriqc")
    r = _run(server, owner, ses, modality='["T1w","bold"]', nprocs=4, species="rat")
    assert r.output_status.startswith(b"200"), r.json
    kwargs = _decoded(_only_job())["kwargs"]
    assert sorted(i["modality"] for i in kwargs["inputs"]) == ["T1w", "bold"]
    assert kwargs["params"]["nprocs"] == 4 and kwargs["params"]["species"] == "rat"
    r = _run(server, owner, ses, modality="T1w,FLAIR", force=True)
    assert r.output_status.startswith(b"400")


def test_409_col_job_id_e_force_annulla_il_precedente(server, owner):
    ses, _ = _make_session(owner, mods=("T1w",))
    first = _run(server, owner, ses).json["job_id"]
    r = _run(server, owner, ses)
    assert r.output_status.startswith(b"409") and r.json["extra"]["job_id"] == first
    assert first in r.json["message"]
    second = _run(server, owner, ses, force=True).json["job_id"]
    old = Job().load(first, force=True, includeLog=True)
    assert old["status"] == CANCELED and old["diademaSupersededBy"] == second
    assert f"Superseded by job {second}" in "".join(old["log"])
    ses = Folder().load(ses["_id"], force=True)
    assert ses["diadema"]["mriqc"] == {**ses["diadema"]["mriqc"], "job_id": second, "status": "queued"}
    assert {i["diadema"]["mriqc"]["status"] for i in Item().find({"diadema.mriqc": {"$exists": True}})} == {"queued"}


def test_job_celery_superato_non_scrive_piu_sulla_sessione(server, owner, monkeypatch):
    from girder.models.token import Token

    from girder_bids_hive import tasks

    class Sent:
        id = "celery-id"

    monkeypatch.setattr(tasks.run_lstai_task, "apply_async", lambda **kw: Sent())
    ses, _ = _make_session(owner, mods=("T1w", "FLAIR"))
    first = _run(server, owner, ses, tool="lstai").json["job_id"]
    assert Job().load(first, force=True)["meta"]["session"] == f"#folder/{ses['_id']}"
    second = _run(server, owner, ses, tool="lstai", force=True).json["job_id"]
    assert Job().load(first, force=True)["diademaSupersededBy"] == second
    token = Token().createToken(user=owner, days=1, scope=["core.data.read", "core.data.write", f"jobs.job_{first}"])
    r = server.request(path=f"/bids_hive/session/{ses['_id']}/processing/lstai", method="PUT", token=token,
                       body=json.dumps({"status": "error"}), type="application/json")
    assert r.json["updated"] is False
    assert Folder().load(ses["_id"], force=True)["diadema"]["lstai"]["status"] == "queued"


def test_storico_con_read_senza_segreti_e_versione(server, admin, owner, outsider, worker):
    ses, items = _make_session(owner, mods=("T1w",))
    reader = User().createUser(login="reader", password="password123", firstName="R", lastName="R",
                               email="reader@example.org")
    job_id = _run(server, owner, ses, timeout=600).json["job_id"]
    claim = _claim(server, _key_token(worker)).json
    r = server.request(path=f"/bids_hive/job/{job_id}/results", method="POST", token=claim["jobToken"],
                       body=json.dumps({"results": {"mriqc_version": "MRIQC v1.2.3"}, "items": {}}),
                       type="application/json")
    assert r.output_status.startswith(b"200"), r.json
    subject = Folder().load(ses["parentId"], force=True)
    dataset = Folder().load(subject["parentId"], force=True)
    Folder().setUserAccess(ses, reader, AccessType.READ, save=True)
    Folder().setUserAccess(dataset, outsider, None, save=True)

    def history(user, folder):
        return server.request(path=f"/bids_hive/folder/{folder['_id']}/jobs", user=user)

    for user, folder in ((reader, ses), (admin, dataset), (owner, dataset)):
        r = history(user, folder)
        assert r.output_status.startswith(b"200"), r.json
        (entry,) = r.json
        assert entry["job_id"] == job_id and entry["tool"] == "mriqc" and entry["session_folder_id"] == str(ses["_id"])
        assert entry["user"]["login"] == owner["login"] and entry["params"]["timeout"] == 600
        assert entry["tool_version"] == "MRIQC v1.2.3" and entry["status"]
        text = json.dumps(r.json)
        assert claim["jobToken"] not in text and claim["dataToken"] not in text and "Token" not in text
    assert history(outsider, ses).output_status.startswith(b"403")
    assert history(None, ses).output_status.startswith(b"401")


def test_analisi_di_gruppo_sul_dataset(server, owner, worker):
    ses, _ = _make_session(owner, mods=("T1w",))
    subject = Folder().load(ses["parentId"], force=True)
    dataset = Folder().load(subject["parentId"], force=True)
    _approve("mriqc-group")

    def launch(folder, **params):
        return server.request(path=f"/bids_hive/dataset/{folder['_id']}/run/mriqc-group", method="POST",
                              user=owner, params=params, exception=True)

    assert launch(subject).output_status.startswith(b"400")  # non e' la radice di un dataset
    r = launch(dataset)
    assert r.output_status.startswith(b"200"), r.json
    job_id = r.json["job_id"]
    assert launch(dataset).json["extra"]["job_id"] == job_id
    assert _decoded(_only_job())["kwargs"]["derivative"] == "mriqc"
    claim = _claim(server, _key_token(_make_worker("gruppo")), caps=("mriqc-group",)).json

    def upload(name, dir):
        return server.request(path=f"/bids_hive/job/{job_id}/target/file", method="POST", token=claim["jobToken"],
                              params={"name": name, "dir": dir}, body=b"a\tb\n", type=OCTET,
                              additionalHeaders=[("Content-Length", "4")])

    assert upload("group_T1w.tsv", "root").output_status.startswith(b"200")
    mriqc = Folder().findOne({"name": "mriqc"})
    assert Item().findOne({"folderId": mriqc["_id"], "name": "group_T1w.tsv"})
    assert upload("x.json", "reports").output_status.startswith(b"400")
    r = server.request(path=f"/bids_hive/job/{job_id}/target/results", method="POST", token=claim["jobToken"],
                       body=json.dumps({"results": {"mriqc-group_version": "1"}}), type="application/json")
    assert r.output_status.startswith(b"200"), r.json
    assert Job().load(job_id, force=True)["diademaToolVersion"] == "1"
    assert not Folder().findOne({"name": "mriqc-group"})


# ── correzioni dalla revisione ───────────────────────────────────────────────


def _dataset_of(ses):
    subject = Folder().load(ses["parentId"], force=True)
    return Folder().load(subject["parentId"], force=True)


def _content(folder, name):
    item = Item().findOne({"folderId": folder["_id"], "name": name})
    (f,) = Item().childFiles(item)
    with File().open(f) as fh:
        return fh.read().decode()


def test_mriqc_celery_una_sola_modalita(server, owner, monkeypatch):
    from girder_bids_hive import rest, tasks

    sent = []

    class Sent:
        id = "celery-id"

    monkeypatch.setitem(rest._TOOL_CONFIG["mriqc"], "pull", False)
    monkeypatch.setattr(tasks.run_mriqc_task, "apply_async", lambda **kw: sent.append(kw["kwargs"]) or Sent())
    ses, _ = _make_session(owner, mods=("T1w", "bold"))
    r = _run(server, owner, ses, modality='["T1w","bold"]')
    assert r.output_status.startswith(b"400"), r.json
    assert not sent
    assert _run(server, owner, ses, modality='["bold"]').output_status.startswith(b"200")
    assert sent[0]["modality_filter"] == "bold"


def _mriqc_dir(owner, ses, description, ignore):
    dataset = _dataset_of(ses)
    mriqc = _sub(owner, _sub(owner, dataset, "derivatives"), "mriqc")
    _file(owner, mriqc, "dataset_description.json", json.dumps(description).encode())
    _file(owner, mriqc, ".bidsignore", ignore)
    return mriqc


def _finish(server, job, token, version="MRIQC v26.1.1"):
    r = server.request(path=f"/bids_hive/job/{job['_id']}/results", method="POST", token=token,
                       body=json.dumps({"results": {"mriqc_version": version}, "items": {}}),
                       type="application/json")
    assert r.output_status.startswith(b"200"), r.json


@pytest.mark.parametrize("generator,updated", [("MRIQC", True), ("altro", False)])
def test_derivati_di_25_1_aggiornati_senza_togliere_righe(server, owner, worker, session, generator, updated):
    folder, _ = session
    _approve("mriqc")
    old = {"Name": "mio", "GeneratedBy": [{"Name": generator, "Version": "25.1.0"}]}
    mriqc = _mriqc_dir(owner, folder, old, b"logs/\nmine/")
    job, claim = _running(server, owner, worker, folder)
    _finish(server, job, claim["jobToken"])
    lines = _content(mriqc, ".bidsignore").splitlines()
    assert lines[:2] == ["logs/", "mine/"] and lines.count("logs/") == 1 and "*+iqms.parquet" in lines
    description = json.loads(_content(mriqc, "dataset_description.json"))
    assert description["Name"] == "mio"
    assert description["GeneratedBy"][0]["Version"] == ("26.1.1" if updated else "25.1.0")


@pytest.mark.parametrize("ours", [True, False])
def test_vecchio_json_di_25_1_rimosso_solo_se_caricato_dal_plugin(server, owner, worker, session, ours):
    folder, _ = session
    dataset = _dataset_of(folder)
    anat = dataset
    for name in ("derivatives", "mriqc", "sub-001", "ses-01", "anat"):
        anat = _sub(owner, anat, name)
    old = _file(owner, anat, "sub-001_ses-01_T1w.json")["itemId"]
    if ours:  # risultati del run precedente, come li lascia il server
        Folder().update({"_id": folder["_id"]},
                        {"$set": {"diadema.mriqc.results": {"derivative_item_ids": [str(old)]}}})
        folder = Folder().load(folder["_id"], force=True)
    job, claim = _running(server, owner, worker, folder)
    r = _derivative(server, job["_id"], claim["jobToken"], name="sub-001_ses-01_T1w+iqms.json")
    assert r.output_status.startswith(b"200"), r.json
    assert (Item().load(old, force=True) is None) is ours
    log = "".join(Job().load(job["_id"], force=True, includeLog=True).get("log") or [])
    assert ("sub-001_ses-01_T1w.json" in log) is not ours


def test_radice_del_gruppo_ammette_solo_le_tabelle(server, owner):
    ses, _ = _make_session(owner, mods=("T1w",))
    _approve("mriqc-group")
    dataset = _dataset_of(ses)
    job_id = server.request(path=f"/bids_hive/dataset/{dataset['_id']}/run/mriqc-group", method="POST",
                            user=owner).json["job_id"]
    claim = _claim(server, _key_token(_make_worker("gruppo")), caps=("mriqc-group",)).json

    def upload(name, dir="root"):
        r = server.request(path=f"/bids_hive/job/{job_id}/target/file", method="POST", token=claim["jobToken"],
                           params={"name": name, "dir": dir}, body=b"abcd", type=OCTET,
                           additionalHeaders=[("Content-Length", "4")])
        return int(r.output_status.split()[0])

    assert [upload(n) for n in ("group_T1w.tsv", "group_bold.html")] == [200, 200]
    bad = ("dataset_description.json", ".bidsignore", "group_T1w.json", "group_../x.tsv", "sub-01_T1w.html")
    assert [upload(n) for n in bad] == [400] * len(bad)
    assert upload("mriqc-group.log", "logs") == 200


def test_upload_freesurfer_superato_non_chiude_la_run_nuova(server, owner, monkeypatch):
    from girder.models.token import Token

    from girder_bids_hive import tasks

    class Sent:
        id = "celery-id"

    monkeypatch.setattr(tasks.run_freesurfer_task, "apply_async", lambda **kw: Sent())
    ses, _ = _make_session(owner, mods=("T1w",))
    first = _run(server, owner, ses, tool="freesurfer").json["job_id"]
    Job().update({"_id": Job().load(first, force=True)["_id"]}, {"$set": {"status": 3}})
    Folder().update({"_id": ses["_id"]}, {"$set": {"diadema.freesurfer.status": "uploading"}})
    second = _run(server, owner, ses, tool="freesurfer", force=True).json["job_id"]
    assert Job().load(first, force=True)["diademaSupersededBy"] == second
    token = Token().createToken(user=owner, days=1, scope=["core.data.read", "core.data.write", f"jobs.job_{first}"])
    r = server.request(path=f"/bids_hive/session/{ses['_id']}/processing/freesurfer", method="PUT", token=token,
                       body=json.dumps({"status": "completed"}), type="application/json")
    assert r.json["updated"] is False
    assert Folder().load(ses["_id"], force=True)["diadema"]["freesurfer"]["status"] == "queued"


def test_storico_e_sidecar_rispettano_le_cartelle_private(server, owner):
    from girder_bids_hive.rest import _bids_metadata

    ses, items = _make_session(owner, mods=("T1w",))
    reader = User().createUser(login="reader", password="password123", firstName="R", lastName="R",
                               email="reader@example.org")
    dataset = _dataset_of(ses)
    subject = Folder().load(ses["parentId"], force=True)
    _file(owner, dataset, "T1w.json")
    assert _run(server, owner, ses).output_status.startswith(b"200")
    for folder in (dataset, subject):
        Folder().setUserAccess(folder, reader, AccessType.READ, save=True)
    Folder().setUserAccess(Folder().load(ses["_id"], force=True), reader, None, save=True)
    Folder().setPublic(Folder().load(ses["_id"], force=True), False, save=True)

    r = server.request(path=f"/bids_hive/folder/{dataset['_id']}/jobs", user=reader)
    assert r.output_status.startswith(b"200") and r.json == []

    def aux():
        inputs = [{"item_id": str(items["T1w"][0]["_id"]), "modality": "T1w", "datatype": "anat",
                   "_name": "sub-001_ses-01_T1w.nii.gz"}]
        return [a["path"] for a in _bids_metadata(reader, Folder().load(ses["_id"], force=True), inputs, "001", "01")]

    assert "T1w.json" in aux()
    Folder().setUserAccess(Folder().load(dataset["_id"], force=True), reader, None, save=True)
    Folder().setPublic(Folder().load(dataset["_id"], force=True), False, save=True)
    assert "T1w.json" not in aux()
    assert "diademaTarget.folderId_1_created_-1" in Job().collection.index_information()
