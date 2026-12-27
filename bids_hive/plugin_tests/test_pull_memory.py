"""Bug #62 e #67: causa leggibile sulla sessione, requeue dopo un worker perso, rifiuto al claim per memoria,
versione, container, README dei derivati (senza Authors). Solo dati sintetici."""

import datetime
import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.notification import Notification
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive import pull_jobs
from girder_bids_hive.manifest import digest
from girder_bids_hive.models.worker_contact import WorkerContact
from girder_bids_hive.pull_jobs import claim_job, reap_expired
from girder_bids_hive.settings import PluginSettings

from .test_pull_jobs import (  # noqa: F401  (fixture)
    SUCCESS,
    ERROR,
    QUEUED,
    RUNNING,
    _expire_lease,
    _job,
    _reload,
    _token_alive,
    _worker_api_url,
    owner,
)
from .test_pull_results import (  # noqa: F401  (fixture)
    _assetstore,
    _dataset_root,
    _payload,
    _results,
    _running,
    _text_of,
    _walk,
    session,
    worker,
)
from .test_pull_workers import _claim, _pull, _queue, _set


def _on_folder(owner):
    """Job legato a una cartella che ne porta lo stato, come dopo il lancio."""
    folder = Folder().createFolder(owner, "ses-01", parentType="user", creator=owner)
    job = _job(owner)
    Job().update({"_id": job["_id"]}, {"$set": {"sessionFolderId": str(folder["_id"]), "tool": "mriqc"}})
    Folder().update({"_id": folder["_id"]},
                    {"$set": {"diadema.mriqc": {"job_id": str(job["_id"]), "status": "queued"}}})
    claim_job(["mriqc"], worker="w")
    return folder, _reload(job)


def _state(folder):
    return Folder().load(folder["_id"], force=True)["diadema"]["mriqc"]


@pytest.mark.parametrize("progress,shown", [
    ("Out of memory: limit 16.0 GiB, peak 16.0 GiB", "Out of memory: limit 16.0 GiB, peak 16.0 GiB"),
    ("Out of memory (worker killed): limit 16.0 GiB", "Out of memory (worker killed): limit 16.0 GiB"),
    ("MRIQC running", "Error while running the job."),
])
def test_causa_dell_errore_sulla_sessione_e_nessun_rilancio(server, owner, progress, shown):
    folder, job = _on_folder(owner)
    Job().updateJob(job, status=ERROR, progressMessage=progress)
    reap_expired()
    assert _state(folder)["status"] == "error" and _state(folder)["error"]["message"] == shown
    assert _reload(job)["status"] == ERROR


def test_lease_scaduta_dice_worker_perso_e_tentativo(server, owner):
    folder, job = _on_folder(owner)
    _expire_lease(job)
    reap_expired()
    job = _reload(job)
    assert job["status"] == QUEUED and job["progress"]["message"] == "Worker lost, attempt 1 of 3"
    assert _state(folder)["status"] == "queued"
    claim_job(["mriqc"], worker="w")
    assert _reload(job)["progress"]["message"] == ""
    _expire_lease(job, attempts=3)
    reap_expired()
    assert _reload(job)["status"] == ERROR
    assert _state(folder)["error"]["message"] == "Worker lost, attempt 3 of 3"


def _approve(memory_gb):
    manifest = {"tool": "mriqc", "version": 1, "resources": {"memory_gb": memory_gb}}
    Setting().collection.update_one(
        {"key": PluginSettings.TOOL_MANIFESTS},
        {"$set": {"value": {"mriqc": {**manifest, "digest": digest(manifest)}}}}, upsert=True)
    return manifest


def _body(manifest, **memory):
    return {"version": "1", "tools": ["mriqc"], "manifests": {"mriqc": manifest}, **memory}


def test_worker_troppo_piccolo_non_prende_il_job_e_non_lo_conta(server, owner):
    _set(_pull())
    manifest = _approve(12)
    job = _job(owner)
    assert _claim(server, body=_body(manifest, memory_gib=8.0)).json["job"] is None
    assert _queue(server).json == {"queued": 0}
    job = _reload(job)
    assert job["status"] == QUEUED
    assert job["progress"]["message"] == "Waiting for a worker with at least 12 GiB of memory"
    assert _claim(server, body=_body(manifest, memory_gib=16.0)).json["job"]["_id"] == str(job["_id"])


@pytest.mark.parametrize("memory", [{}, {"memory_gib": None}, {"memory_gib": "tanta"}, {"memory_gib": 12.0}])
def test_worker_che_non_dichiara_o_basta_prende_il_job(server, owner, memory):
    _set(_pull())
    manifest = _approve(12)
    _job(owner)
    assert _queue(server).json == {"queued": 1}
    assert _claim(server, body=_body(manifest, **memory)).json["job"]


def test_dispatcher_push_usa_la_memoria_di_health(server, owner, monkeypatch):
    _set({"name": "r", "url": "http://r:8000", "tools": ["mriqc"]})
    manifest = _approve(12)
    job = _job(owner)
    health = {"status": "idle", "manifests": {"mriqc": digest(manifest)}, "memory_gib": 8}
    monkeypatch.setattr(pull_jobs, "_health", lambda w, timeout=None: health)
    delivered = []
    monkeypatch.setattr(pull_jobs, "_deliver", lambda w, p: delivered.append(p) or True)
    pull_jobs.dispatch()
    assert not delivered and _reload(job)["status"] == QUEUED
    health["memory_gib"] = 16
    pull_jobs.dispatch()
    assert delivered and _reload(job)["status"] == RUNNING


def _provenance(pipeline):
    logs = _walk(pipeline, ["logs"])
    item = next(i for i in Item().find({"folderId": logs["_id"]}) if i["name"].endswith("_provenance.json"))
    return json.loads(_text_of(logs, item["name"]))


def test_picco_di_memoria_nella_provenienza(server, owner, worker, session):
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    payload = _payload(items[0])
    payload["results"]["memory_peak_gib"] = 25.4
    assert _results(server, job["_id"], body["jobToken"], payload).status == "200 OK"
    assert _provenance(_walk(_dataset_root(), ["derivatives", "mriqc"]))["memoryPeakGiB"] == 25.4


def test_nota_di_attesa_non_tocca_un_job_preso_intanto_da_un_altro_worker(server, owner, monkeypatch):
    """Il job letto QUEUED da un worker piccolo e' gia' RUNNING per un altro: token, stato e cartella restano."""
    _approve(12)
    folder = Folder().createFolder(owner, "ses-01", parentType="user", creator=owner)
    job = _job(owner)
    Job().update({"_id": job["_id"]}, {"$set": {"sessionFolderId": str(folder["_id"]), "tool": "mriqc"}})
    Folder().update({"_id": folder["_id"]},
                    {"$set": {"diadema.mriqc": {"job_id": str(job["_id"]), "status": "queued"}}})
    stale = _reload(job)
    token = claim_job(["mriqc"], worker="grande")["jobToken"]
    before = _reload(job)
    monkeypatch.setattr(Job, "find", lambda self, *a, **k: [stale])
    assert pull_jobs._fits(["mriqc"], 8) == []
    monkeypatch.undo()
    assert _token_alive(token) and _state(folder)["status"] == "running"
    after = _reload(job)
    assert after["status"] == RUNNING and after["progress"] == before["progress"]


def test_nota_di_attesa_su_un_job_con_progresso(server, owner):
    _approve(12)
    job = _job(owner)
    Job().update({"_id": job["_id"]}, {"$set": {"progress": {"message": "x", "current": 5, "total": 100}}})
    pull_jobs._fits(["mriqc"], 8)
    assert _reload(job)["progress"] == {
        "message": "Waiting for a worker with at least 12 GiB of memory", "current": 5, "total": 100}


def test_contatto_vecchio_non_filtra_la_coda(server, owner):
    """L'admin alza i limiti del pod: senza un job contato KEDA non ne creerebbe piu' e nessuno lo direbbe."""
    _set(_pull())
    manifest = _approve(12)
    _job(owner)
    _claim(server, body=_body(manifest, memory_gib=8))
    assert _queue(server).json == {"queued": 0}
    old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=pull_jobs.MEMORY_CONTACT_SECONDS + 1)
    WorkerContact().collection.update_one({"_id": "remote"}, {"$set": {"at": old}})
    assert _queue(server).json == {"queued": 1}


@pytest.mark.parametrize("memory", [10 ** 30, 1e6, -1, True])
def test_memoria_fuori_misura_ignorata(server, owner, memory):
    _set(_pull())
    manifest = _approve(12)
    _job(owner)
    resp = _claim(server, body=_body(manifest, memory_gib=memory))
    assert resp.output_status.startswith(b"200") and resp.json["job"]


def _files(server, owner, worker, session, version, image=None):
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    payload = _payload(items[0])
    payload["results"]["mriqc_version"] = version
    if image:
        payload["results"]["container_image"] = image
        payload["items"][str(items[0]["_id"])]["container_image"] = image  # come FreeSurfer e LST-AI
    assert _results(server, job["_id"], body["jobToken"], payload).status == "200 OK"
    pipeline = _walk(_dataset_root(), ["derivatives", "mriqc"])
    return pipeline, json.loads(_text_of(pipeline, "dataset_description.json"))


def test_derivato_con_readme_container_e_unknown_sostituito(server, owner, worker, session):
    pipeline, desc = _files(server, owner, worker, session, "unknown")
    assert desc["GeneratedBy"] == [{"Name": "mriqc", "Version": "unknown"}]
    assert "Authors" not in desc  # chi ha lanciato resta in Girder, non nel dataset esportato
    assert "mriqc" in _text_of(pipeline, "README")
    assert "container" not in _text_of(pipeline, "README")  # senza Container non lo si cita

    image = "registry.example.org/neurogirder/mriqc-worker@sha256:" + "a" * 64
    pipeline, desc = _files(server, owner, worker, session, "MRIQC v26.1.1", image)
    assert "registry.example.org" not in _text_of(pipeline, "dataset_description.json") + _text_of(pipeline, "README")
    assert desc["GeneratedBy"] == [{"Name": "mriqc", "Version": "26.1.1",
                                    "Container": {"Type": "docker", "Tag": image.split("/", 1)[1]}}]
    assert len(list(Item().find({"folderId": pipeline["_id"], "name": "README"}))) == 1
    saved = Folder().load(session[0]["_id"], force=True)["diadema"]["mriqc"]["results"]
    assert saved["container_image"] == image.split("/", 1)[1]  # nemmeno nei risultati letti via REST
    assert "registry.example.org" not in str(Item().load(session[1][0]["_id"], force=True).get("diadema"))


@pytest.mark.parametrize("image", ["a b\nc", "x" * 600, {"a": 1}, "docker://reg.lan/x", "reg.lan/"])
def test_immagine_non_valida_ignorata(server, owner, worker, session, image):
    _, desc = _files(server, owner, worker, session, "26.1.1", image)
    assert "Container" not in desc["GeneratedBy"][0]


@pytest.mark.parametrize("image,expected", [
    ("harbor.lan:5000/neurogirder/w:1", "neurogirder/w:1"), ("localhost/w@sha256:ab", "w@sha256:ab"),
    ("10.0.0.1/a/w", "a/w"), ("neurogirder/w:1", "neurogirder/w:1"), ("w:1.2.0", "w:1.2.0"),
])
def test_immagine_senza_host_del_registry(image, expected):
    from girder_bids_hive.rest import _image_without_host

    assert _image_without_host(image) == expected


def test_job_senza_worker_abilitato_dice_perche_aspetta(server, owner):
    message = "No enabled worker offers 'mriqc': ask an admin (Workers page)"
    _set(_pull(enabled=False))
    job = _job(owner)
    pull_jobs.dispatch()
    assert _reload(job)["status"] == QUEUED and _reload(job)["progress"]["message"] == message
    _set(_pull())  # di nuovo disponibile: il messaggio sparisce senza aspettare il claim
    pull_jobs.dispatch()
    assert _reload(job)["status"] == QUEUED and not _reload(job)["progress"]["message"]
    _set()
    pull_jobs.dispatch()
    assert _reload(job)["progress"]["message"] == message


def test_risorse_effettive_nella_provenienza(server, owner, worker, session):
    """#83: solo le chiavi note con numeri entro i limiti; il resto del worker si ignora."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    payload = _payload(items[0])
    payload["results"]["resources"] = {"nprocs": 16, "mem_gb": 27, "openmp": 10 ** 9, "threads": True,
                                       "timeout": 1, "altro": "x"}
    assert _results(server, job["_id"], body["jobToken"], payload).status == "200 OK"
    effective = _provenance(_walk(_dataset_root(), ["derivatives", "mriqc"]))["effective"]
    assert effective["params"]["nprocs"] == 16 and effective["params"]["mem_gb"] == 27
    assert not {"openmp", "threads", "altro"} & set(effective["params"]) and effective.get("timeout") != 1


@pytest.mark.parametrize("final", [JobStatus.CANCELED, ERROR, SUCCESS])
def test_avviso_di_progresso_chiuso_alla_fine_del_job(server, owner, monkeypatch, final):
    """#81: cancel e reaper cambiano solo lo stato: senza notifica l'avviso "running" resta nel browser."""
    sent = []
    monkeypatch.setattr(Notification, "flush", lambda self: sent.append(self._payload))
    _, job = _on_folder(owner)
    Job().updateJob(job, progressCurrent=22, progressTotal=100, progressMessage="MRIQC running")
    del sent[:]
    Job().updateJob(job, status=final)
    progress = [p for p in sent if p["type"] == "progress"]
    assert [(p["_id"], p["data"]["state"]) for p in progress] == [
        (str(job["_id"]), JobStatus.toNotificationStatus(final))]
    assert progress[0]["data"]["message"] != "MRIQC running"
    del sent[:]
    Job().updateJob(job, log="dopo\n")
    assert not [p for p in sent if p["type"] == "progress"]
