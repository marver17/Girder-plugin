"""
Test I3a: bersagli generici dei job pull (`girder_bids_hive.targets`) e manifest `inputs.mode: dataset`.

  - manifest dataset: valido; niente etichette BIDS nel comando, niente risultati per input, exclude relativo;
  - launch: kind e tool registrati, manifest dataset approvato, accesso e `check` del plugin chiamante,
    limite di dimensione sul sottoalbero, job senza sessione, claim anti doppio lancio, force, timeout;
  - stato su `folder.diadema.<tool>` guidato dal job (claim, requeue, cancel, errore, SUCCESS senza
    risultati), un vecchio job non tocca un rilancio, nessun item toccato; cancel.
Solo dati sintetici.
"""

import copy
import datetime
import json

import pytest
from bson import ObjectId
from girder.constants import AccessType
from girder.exceptions import AccessException, RestException, ValidationException
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.token import Token
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder_bids_hive import pull_jobs, targets  # noqa: E402
from girder_bids_hive.manifest import validate_manifest  # noqa: E402
from girder_bids_hive.settings import PluginSettings  # noqa: E402

from .test_pull_jobs import outsider, owner  # noqa: E402,F401

TOOL = "bids-validator"  # cartella derivatives/bids-validator/ (decisione dell'utente)
KIND = "test.dataset"
MANIFEST = {
    "tool": TOOL, "version": 1, "title": "BIDS validation",
    "inputs": {"mode": "dataset", "layout": "bids", "exclude": ["derivatives"]},
    "params": {"timeout": {"type": "integer", "default": 600, "min": 60, "max": 3600, "label": "Timeout"}},
    "command": ["bids-validator", "{input_dir}", "--json", "{output_dir}/report.json"],
    "results": {"dataset": {"report": "report.json", "summary": "bids_validator"}},
}


@pytest.fixture
def target(server):
    """Kind di prova: la cartella non deve chiamarsi `bad*`; limite di 1000 byte."""
    def check(folder, user):
        if folder["name"].startswith("bad"):
            raise RestException("Not a valid target.", 400)

    Setting().set(PluginSettings.TOOL_MANIFESTS, {TOOL: copy.deepcopy(MANIFEST)})
    targets.register_target(KIND, tools=(TOOL,), check=check, max_bytes=1000)
    yield
    targets._TARGETS.pop(KIND, None)


def _dataset(owner, name="ds", sizes=(100,)):
    """Cartella nello spazio utente con un item diretto e uno in una sottocartella per dimensione."""
    folder = Folder().createFolder(owner, name, parentType="user", creator=owner)
    sub = Folder().createFolder(folder, "sub-01", parentType="folder", creator=owner)
    for i, size in enumerate(sizes):
        for parent in (folder, sub):
            item = Item().createItem(f"f{i}.json", owner, parent)
            Item().update({"_id": item["_id"]}, {"$set": {"size": size}}, multi=False)
    return Folder().load(folder["_id"], force=True)


def _state(folder):
    return (Folder().load(folder["_id"], force=True).get("diadema") or {}).get(TOOL) or {}


def _job(result):
    return Job().load(result["job_id"], force=True, includeLog=False)


# ── manifest ─────────────────────────────────────────────────────────────────


def test_dataset_manifest_is_normalized():
    m = validate_manifest(copy.deepcopy(MANIFEST), TOOL)
    assert m["inputs"] == {"mode": "dataset", "layout": "bids", "exclude": ["derivatives"]}
    assert m["results"] == {"dataset": {"report": "report.json", "summary": "bids_validator"}}
    assert m["params"]["timeout"]["default"] == 600


@pytest.mark.parametrize("change", [
    lambda m: m["command"].append("{participant}"),  # niente etichette BIDS in un job sul dataset
    lambda m: m.update(results={"per_input": {"derivatives": ["x"]}}),
    lambda m: m["inputs"].update(exclude=["../etc"]),
    lambda m: m["inputs"].update(exclude="derivatives"),
    lambda m: m["inputs"].update(modalities=["T1w"]),
    lambda m: m.update(params={"modality": {"type": "enum", "values": ["T1w"], "label": "M"}}),
    lambda m: m["results"]["dataset"].update(report="/abs/report.json"),
    lambda m: m["results"]["dataset"].update(report="{stem}.json"),
    lambda m: m["results"]["dataset"].update(summary="Bad Parser!"),
])
def test_dataset_manifest_rejects(change):
    m = copy.deepcopy(MANIFEST)
    change(m)
    with pytest.raises(ValidationException):
        validate_manifest(m, TOOL)


# ── launch ───────────────────────────────────────────────────────────────────


def test_launch_creates_target_job(target, owner):
    folder = _dataset(owner, sizes=(100, 200))
    out = targets.launch(KIND, folder, TOOL, owner)
    job = _job(out)
    assert out["status"] == "queued" and job["status"] == JobStatus.QUEUED
    assert "sessionFolderId" not in job and job["public"] is False and job["handler"] == pull_jobs.HANDLER
    assert job["diademaCaps"] == [TOOL]
    assert job["diademaTarget"] == {"kind": KIND, "folderId": str(folder["_id"])}
    assert job["diademaDerivativesRootId"] == str(folder["_id"])
    # dimensione del sottoalbero intero (item diretti e nella sottocartella), timeout di default
    assert job["kwargs"] == {"tool_id": TOOL, "timeout": 600,
                             "target": {"kind": KIND, "folder_id": str(folder["_id"]), "size": 600}}
    assert _state(folder) == {"status": "queued", "job_id": out["job_id"]}


@pytest.mark.parametrize("kind,tool,msg", [
    ("unknown.kind", TOOL, "Unknown target kind"),
    (KIND, "mriqc", "not allowed"),
])
def test_launch_rejects_unregistered(target, owner, kind, tool, msg):
    folder = _dataset(owner)
    with pytest.raises(RestException, match=msg):
        targets.launch(kind, folder, tool, owner)
    assert _state(folder) == {} and Job().find().count() == 0


def test_launch_needs_dataset_manifest(target, owner):
    folder = _dataset(owner)
    Setting().set(PluginSettings.TOOL_MANIFESTS, {})
    with pytest.raises(RestException, match="no approved manifest"):
        targets.launch(KIND, folder, TOOL, owner)
    assert _state(folder) == {}


def test_launch_needs_write_and_check(target, owner, outsider):
    folder = _dataset(owner)
    Folder().setUserAccess(folder, outsider, AccessType.READ, save=True)
    with pytest.raises(AccessException):
        targets.launch(KIND, folder, TOOL, outsider)
    bad = _dataset(owner, name="bad-ds")
    with pytest.raises(RestException, match="Not a valid target"):
        targets.launch(KIND, bad, TOOL, owner)
    assert _state(folder) == {} and _state(bad) == {} and Job().find().count() == 0


def test_launch_rejects_too_large(target, owner):
    folder = _dataset(owner, sizes=(400, 101))  # 1002 byte nel sottoalbero, limite 1000
    with pytest.raises(RestException) as exc:
        targets.launch(KIND, folder, TOOL, owner)
    assert exc.value.code == 413 and _state(folder) == {}


@pytest.mark.parametrize("timeout", [59, 3601])
def test_launch_rejects_timeout_out_of_range(target, owner, timeout):
    with pytest.raises(RestException, match="timeout"):
        targets.launch(KIND, _dataset(owner), TOOL, owner, timeout=timeout)


def test_second_launch_conflicts_unless_forced(target, owner):
    folder = _dataset(owner)
    first = targets.launch(KIND, folder, TOOL, owner)
    with pytest.raises(RestException) as exc:
        targets.launch(KIND, Folder().load(folder["_id"], force=True), TOOL, owner)
    assert exc.value.code == 409 and _state(folder)["job_id"] == first["job_id"]
    second = targets.launch(KIND, folder, TOOL, owner, force=True, timeout=120)
    assert _state(folder) == {"status": "queued", "job_id": second["job_id"]}
    assert _job(second)["kwargs"]["timeout"] == 120


# ── stato guidato dal job ────────────────────────────────────────────────────


def test_state_follows_job_without_touching_items(target, owner):
    folder = _dataset(owner)
    out = targets.launch(KIND, folder, TOOL, owner)
    payload = pull_jobs.claim_job([TOOL], worker="w1")
    assert payload["job"]["kwargs"]["target"]["folder_id"] == str(folder["_id"])
    assert _state(folder)["status"] == "running"
    Job().updateJob(_job(out), status=JobStatus.QUEUED)  # requeue del reaper
    assert _state(folder)["status"] == "queued"
    Job().updateJob(_job(out), status=JobStatus.RUNNING)
    Job().updateJob(_job(out), status=JobStatus.SUCCESS)
    state = _state(folder)
    assert state["status"] == "error" and state["error"]["message"] == "Job finished without results."
    assert all("diadema" not in i for i in Item().find({}))


def test_error_and_old_job_do_not_overwrite_relaunch(target, owner):
    folder = _dataset(owner)
    old = targets.launch(KIND, folder, TOOL, owner)
    new = targets.launch(KIND, folder, TOOL, owner, force=True)
    pull_jobs.claim_job([TOOL], worker="w1")  # prende il piu' vecchio
    Job().updateJob(_job(old), status=JobStatus.ERROR)
    assert _state(folder) == {"status": "queued", "job_id": new["job_id"]}
    pull_jobs.claim_job([TOOL], worker="w2")
    Job().updateJob(_job(new), status=JobStatus.ERROR)
    assert _state(folder)["status"] == "error"


def test_cancel(target, owner):
    folder = _dataset(owner)
    with pytest.raises(RestException, match="No active"):
        targets.cancel(KIND, folder, TOOL, owner)
    out = targets.launch(KIND, folder, TOOL, owner)
    assert targets.cancel(KIND, Folder().load(folder["_id"], force=True), TOOL, owner) == {"job_id": out["job_id"]}
    assert _job(out)["status"] == JobStatus.CANCELED and _state(folder)["status"] == "cancelled"


def test_cancel_closes_state_of_a_finished_job(target, owner):
    """Stato rimasto attivo con il job gia' chiuso (o di un'altra cartella): il cancel lo chiude."""
    folder = _dataset(owner)
    out = targets.launch(KIND, folder, TOOL, owner)
    Job().update({"_id": _job(out)["_id"]}, {"$set": {"status": JobStatus.SUCCESS}}, multi=False)
    targets.cancel(KIND, Folder().load(folder["_id"], force=True), TOOL, owner)
    assert _state(folder)["status"] == "cancelled"


# ── dopo la revisione ────────────────────────────────────────────────────────


def test_session_tools_cannot_be_dataset(server):
    """Un manifest dataset per un tool di sessione romperebbe lanci, client e worker di quel tool."""
    m = {**copy.deepcopy(MANIFEST), "tool": "mriqc"}
    with pytest.raises(ValidationException, match="session tool"):
        Setting().set(PluginSettings.TOOL_MANIFESTS, {"mriqc": m})
    with pytest.raises(ValueError):
        targets.register_target("test.bad", tools=("mriqc",))


@pytest.mark.parametrize("fail", ["createJob", "scheduleJob"])
def test_failed_launch_releases_only_its_claim(target, owner, monkeypatch, fail):
    folder = _dataset(owner)

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(Job, fail, boom)
    with pytest.raises(RuntimeError):
        targets.launch(KIND, folder, TOOL, owner)
    assert _state(folder)["status"] == "error"


def test_failed_forced_launch_does_not_overwrite_another_launch(target, owner, monkeypatch):
    """Il rilascio di un lancio fallito non tocca il job_id scritto da un lancio concorrente."""
    folder = _dataset(owner)
    other = targets.launch(KIND, folder, TOOL, owner)
    original = Job.createJob

    def concurrent_then_fail(self, *args, **kwargs):
        monkeypatch.setattr(Job, "createJob", original)
        targets.launch(KIND, folder, TOOL, owner, force=True)  # vince la corsa
        raise RuntimeError("boom")

    monkeypatch.setattr(Job, "createJob", concurrent_then_fail)
    with pytest.raises(RuntimeError):
        targets.launch(KIND, folder, TOOL, owner, force=True)
    state = _state(folder)
    assert state["status"] == "queued" and state["job_id"] != other["job_id"]


@pytest.mark.parametrize("job_id", ["not-an-id", "foreign"])
def test_cancel_with_foreign_or_malformed_job(target, owner, job_id):
    """Stato copiato da un'altra cartella o job_id sporco: il cancel chiude lo stato, il job altrui resta."""
    folder, source = _dataset(owner), _dataset(owner, name="src")
    foreign = targets.launch(KIND, source, TOOL, owner)
    job_id = foreign["job_id"] if job_id == "foreign" else job_id
    Folder().update({"_id": folder["_id"]}, {"$set": {f"diadema.{TOOL}": {"status": "running", "job_id": job_id}}},
                    multi=False)
    targets.cancel(KIND, Folder().load(folder["_id"], force=True), TOOL, owner)
    assert _state(folder)["status"] == "cancelled"
    assert _job(foreign)["status"] == JobStatus.QUEUED


# ── I3c: risultati dal worker ────────────────────────────────────────────────

OCTET = "application/octet-stream"


@pytest.fixture
def running(target, owner, fsAssetstore):
    """Job sul bersaglio preso da un worker: (cartella, job, job token, token di un altro utente)."""
    folder = _dataset(owner)
    out = targets.launch(KIND, folder, TOOL, owner)
    payload = pull_jobs.claim_job([TOOL], worker="w1")
    return folder, _job(out), payload["jobToken"], Token().createToken(owner)["_id"]


def _file(server, job_id, token, name="report.json", dir="reports", body=b'{"issues": []}'):
    return server.request(path=f"/bids_hive/job/{job_id}/target/file", method="POST", token=token,
                          params={"name": name, "dir": dir}, body=body, type=OCTET, exception=True)


def _code(resp):
    return int(resp.status.split()[0])


def _post_results(server, job_id, token, payload):
    return server.request(path=f"/bids_hive/job/{job_id}/target/results", method="POST", token=token,
                          body=json.dumps(payload), type="application/json", exception=True)


def _path(folder, *names):
    cur = folder
    for name in names[:-1]:
        cur = Folder().findOne({"parentId": cur["_id"], "name": name})
        assert cur, name
    return Item().findOne({"folderId": cur["_id"], "name": names[-1]})


def _text(item):
    (f,) = list(Item().childFiles(item))
    with File().open(f) as fh:
        return fh.read().decode()


def test_file_goes_under_derivatives_and_replaces(server, running):
    folder, job, token, _ = running
    assert _code(_file(server, job["_id"], token)) == 200
    assert _code(_file(server, job["_id"], token, body=b'{"issues": [1]}')) == 200
    item = _path(folder, "derivatives", TOOL, "reports", "report.json")
    assert _text(item) == '{"issues": [1]}'  # stesso nome: file sostituito, un solo file
    assert _code(_file(server, job["_id"], token, name="tool.log", dir="logs")) == 200
    assert _path(folder, "derivatives", TOOL, "logs", "tool.log")


@pytest.mark.parametrize("name,dir", [("../x", "reports"), ("a/b", "logs"), (".hidden", "reports"),
                                      ("ok.json", "anat"), ("ok.json", ""), ("ok.json", "../x")])
def test_file_rejects_bad_name_or_dir(server, running, name, dir):
    folder, job, token, _ = running
    resp = _file(server, job["_id"], token, name=name, dir=dir)
    assert _code(resp) == 400
    assert Folder().findOne({"parentId": folder["_id"], "name": "derivatives"}) is None


def test_results_complete_the_target(server, running):
    folder, job, token, _ = running
    summary = {"errors": 0, "warnings": 2, "codes": {"README_FILE_MISSING": 1}}
    resp = _post_results(server, job["_id"], token, {"results": summary})
    assert _code(resp) == 200
    assert _state(folder) == {"status": "completed", "job_id": str(job["_id"]), "results": summary}
    description = json.loads(_text(_path(folder, "derivatives", TOOL, "dataset_description.json")))
    assert description["DatasetType"] == "derivative" and description["Name"] == "BIDS validation"
    assert _text(_path(folder, "derivatives", TOOL, ".bidsignore")) == "logs/\nreports/\n"
    # SUCCESS dopo i risultati: la cartella resta completed
    Job().updateJob(_job({"job_id": job["_id"]}), status=JobStatus.SUCCESS)
    assert _state(folder)["status"] == "completed"


@pytest.mark.parametrize("payload,code", [
    ({"results": []}, 400),
    ({"results": {}, "items": {}}, 400),
    ({"results": {"$set": 1}}, 400),
    ({"results": {"a.b": 1}}, 400),
    ({"results": {"x": "y" * (300 * 1024)}}, 413),
])
def test_results_rejections_write_nothing(server, running, payload, code):
    folder, job, token, _ = running
    assert _code(_post_results(server, job["_id"], token, payload)) == code
    assert _state(folder)["status"] == "running" and "results" not in _state(folder)


def test_only_the_job_token_of_the_running_job(server, running, owner):
    folder, job, token, user_token = running
    assert _code(_file(server, job["_id"], user_token)) == 403  # token del proprietario
    resp = server.request(path=f"/bids_hive/job/{job['_id']}/target/results", method="POST", user=owner,
                          body=json.dumps({"results": {}}), type="application/json", exception=True)
    assert _code(resp) in (401, 403)
    targets.launch(KIND, Folder().load(folder["_id"], force=True), TOOL, owner, force=True)  # rilancio
    assert _code(_post_results(server, job["_id"], token, {"results": {}})) == 409
    assert _code(_file(server, job["_id"], token)) == 409


def test_owner_without_write_is_rejected(server, running, owner):
    folder, job, token, _ = running
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})  # il primo utente creato e' admin
    Folder().setUserAccess(Folder().load(folder["_id"], force=True), owner, AccessType.READ, save=True)
    assert _code(_file(server, job["_id"], token)) == 403
    assert _code(_post_results(server, job["_id"], token, {"results": {}})) == 403
    assert _state(folder)["status"] == "running"


def test_target_job_token_is_rejected_by_session_routes(server, running):
    folder, job, token, _ = running
    resp = server.request(path=f"/bids_hive/job/{job['_id']}/results", method="POST", token=token,
                          body=json.dumps({"results": {}, "items": {}}), type="application/json", exception=True)
    assert _code(resp) == 409


def test_session_job_token_is_rejected_by_target_routes(server, running):
    """Un job senza bersaglio (sessione) o con la cartella bersaglio cancellata: 409, niente scritto."""
    folder, job, token, _ = running
    Job().update({"_id": job["_id"]}, {"$unset": {"diademaTarget": ""}}, multi=False)
    assert _code(_file(server, job["_id"], token)) == 409
    assert _code(_post_results(server, job["_id"], token, {"results": {}})) == 409
    Job().update({"_id": job["_id"]}, {"$set": {"diademaTarget": {"kind": KIND, "folderId": str(ObjectId())}}},
                 multi=False)
    assert _code(_file(server, job["_id"], token)) == 409


def test_file_size_limits(server, running, monkeypatch):
    from girder_bids_hive import rest

    folder, job, token, _ = running
    monkeypatch.setattr(rest, "_MAX_DERIVATIVE_BYTES", 4)
    assert _code(_file(server, job["_id"], token, body=b"12345")) == 413
    assert Folder().findOne({"parentId": folder["_id"], "name": "derivatives"}) is None


# ── I4: il manifest di bids-validator del worker ─────────────────────────────


def test_worker_bids_validator_manifest_is_valid():
    from pathlib import Path

    import yaml

    raw = yaml.safe_load((Path(__file__).resolve().parents[2]
                          / "hive-worker/hive_worker/manifests/bids-validator.yaml").read_text())
    m = validate_manifest(raw, "bids-validator")
    assert m["inputs"] == {"mode": "dataset", "layout": "bids", "exclude": ["derivatives"]}
    assert m["exit_codes"] == [0, 16] and m["results"]["dataset"]["summary"] == "bids_validator"


@pytest.mark.parametrize("codes", [[], [256], [-1], ["16"], [True], 16])
def test_exit_codes_rejected(codes):
    with pytest.raises(ValidationException, match="exit_codes"):
        validate_manifest({**copy.deepcopy(MANIFEST), "exit_codes": codes}, TOOL)


@pytest.mark.parametrize("tool", ["mriqc", "bids-validator"])
def test_normalized_manifest_validates_again(tool):
    """Approvare un secondo tool rivalida l'intero setting, compreso il manifest gia' normalizzato."""
    from pathlib import Path

    import yaml

    raw = yaml.safe_load((Path(__file__).resolve().parents[2]
                          / f"hive-worker/hive_worker/manifests/{tool}.yaml").read_text())
    once = validate_manifest(raw, tool)
    assert validate_manifest(copy.deepcopy(once), tool) == once


def test_cancel_by_job_id(target, owner):
    folder = _dataset(owner)
    out = targets.launch(KIND, folder, TOOL, owner)
    folder = Folder().load(folder["_id"], force=True)
    with pytest.raises(RestException, match="not the current"):
        targets.cancel(KIND, folder, TOOL, owner, job_id="0" * 24)
    assert _job(out)["status"] == JobStatus.QUEUED
    assert targets.cancel(KIND, folder, TOOL, owner, job_id=out["job_id"]) == {"job_id": out["job_id"]}


def test_target_job_over_its_time_limit_is_an_error(target, owner):
    """La lease e' rinnovata dal heartbeat: il limite di tempo lo mette il server, senza altri tentativi."""
    folder = _dataset(owner)
    out = targets.launch(KIND, folder, TOOL, owner)
    pull_jobs.claim_job([TOOL], worker="w1")
    limit = _job(out)["diademaDeadline"]
    seconds = (limit - _job(out)["diademaLeaseUntil"]).total_seconds() + pull_jobs.LEASE_SECONDS
    assert abs(seconds - (600 + pull_jobs.TARGET_GRACE_SECONDS)) < 30
    pull_jobs.reap_expired()
    assert _job(out)["status"] == JobStatus.RUNNING
    Job().update({"_id": _job(out)["_id"]},
                 {"$set": {"diademaDeadline": limit - datetime.timedelta(days=1)}}, multi=False)
    pull_jobs.reap_expired()
    assert _job(out)["status"] == JobStatus.ERROR and _state(folder)["status"] == "error"


@pytest.mark.parametrize("locked", [("derivatives",), ("derivatives", TOOL)])
def test_launch_needs_write_on_the_destination(target, owner, outsider, locked):
    folder = _dataset(owner)
    Folder().setUserAccess(folder, outsider, AccessType.WRITE, save=True)
    parent = folder
    for name in locked:
        parent = Folder().createFolder(parent, name, creator=owner)
    Folder().setUserAccess(parent, outsider, AccessType.READ, save=True)
    with pytest.raises(RestException, match="No write permission"):
        targets.launch(KIND, folder, TOOL, outsider)
    assert _state(folder) == {} and Job().find().count() == 0


@pytest.mark.parametrize("locked", [(), ("reports",)])
def test_target_upload_respects_acl_of_destination(server, running, owner, locked):
    folder, job, token, _ = running
    parent = folder
    for name in ("derivatives", TOOL, *locked):
        parent = Folder().createFolder(parent, name, creator=owner)
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    Folder().setUserAccess(parent, owner, AccessType.READ, save=True)
    assert _code(_file(server, job["_id"], token)) == 403
    assert not Folder().findOne({"parentId": parent["_id"]})


def test_target_provenance_respects_acl_of_logs(server, running, owner):
    folder, job, token, _ = running
    parent = folder
    for name in ("derivatives", TOOL, "logs"):
        parent = Folder().createFolder(parent, name, creator=owner)
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    Folder().setUserAccess(parent, owner, AccessType.READ, save=True)
    assert _code(_post_results(server, job["_id"], token, {"results": {}})) == 200
    assert not Item().findOne({"folderId": parent["_id"]})
