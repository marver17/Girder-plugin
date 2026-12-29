"""
F4 passo 1: varianti dei derivati, provenienza, conferma di sostituzione, dry-run.

Solo dati sintetici.
"""

import copy
import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.constants import AccessType
from girder.exceptions import RestException, ValidationException
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder.models.user import User
from girder_jobs.constants import JobStatus
from girder_jobs.models.job import Job

from girder_bids_hive import rest, variants
from girder_bids_hive.manifest import validate_manifest
from girder_bids_hive.settings import PluginSettings
from girder_bids_hive.targets import _group_input
from girder_bids_hive.variants import job_kwargs

from .test_manifest_tools import TOOL, TOY
from .test_pull_jobs import _claim, _worker_api_url  # noqa: F401
from .test_pull_results import _results
from .test_pull_switch import _assetstore, _add_item, _make_session, _run, mri_session, outsider, owner  # noqa: F401

# `threads`: esecuzione, non definisce la variante
MANIFEST = {**TOY, "params": {**TOY["params"], "threads": {
    "type": "integer", "default": 1, "min": 1, "max": 8, "label": "Threads", "variant": False}},
    "command": [*TOY["command"], "{threads}"]}


@pytest.fixture
def toy(server):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {TOOL: copy.deepcopy(MANIFEST)})


def _ok(resp):
    assert resp.status == "200 OK", resp.json
    return resp.json


def _upload(server, claim, version="1.0.0", body=b"{}"):
    job = claim["job"]
    kw = job["kwargs"]
    return server.request(
        path=f"/bids_hive/job/{job['_id']}/derivative", method="POST", token=claim["jobToken"],
        params={"name": f"sub-{kw['participant_label']}_ses-{kw['session_label']}_T1w.json", "datatype": "anat",
                "toolVersion": version},
        body=body, type="application/octet-stream", exception=True)


def _complete(server, owner, ses, version="1.0.0", **params):
    """Lancio, claim, un derivato, risultati, job chiuso -> (risposta del lancio, job_id)."""
    launched = _ok(_run(server, owner, ses, tool=TOOL, **params))
    claim = _claim(server, "w1", caps=(TOOL,)).json
    assert claim["job"]["_id"] == launched["job_id"]
    assert _upload(server, claim, version).status == "200 OK"
    item = claim["job"]["kwargs"]["inputs"][0]["item_id"]
    _ok(_results(server, launched["job_id"], claim["jobToken"], {
        "results": {f"{TOOL}_version": version}, "items": {item: {}}}))
    Job().updateJob(Job().load(launched["job_id"], force=True), status=JobStatus.SUCCESS)
    return launched, launched["job_id"]


def _path(*names):
    cur = Folder().findOne({"name": "BIDSDataset"})
    for name in names:
        cur = Folder().findOne({"parentId": cur["_id"], "name": name})
        if cur is None:
            return None
    return cur


def _text(folder, name):
    item = Item().findOne({"folderId": folder["_id"], "name": name})
    with File().open(next(Item().childFiles(item))) as fh:
        return fh.read().decode()


def _derivative_item(variant):
    return Item().findOne({"folderId": _path("derivatives", f"{TOOL}-{variant}", "sub-001", "ses-01",
                                             "anat")["_id"]})


# ── manifest ─────────────────────────────────────────────────────────────────


def test_manifest_variant_keys_are_validated(server):
    flags = {"type": "flags", "allowed": ["-a", "-debug"], "variant_false": ["-debug"], "default": [],
             "label": "F"}
    good = {**MANIFEST, "params": {**MANIFEST["params"], "flags": flags}}
    assert validate_manifest(good)["params"]["threads"]["variant"] is False
    assert validate_manifest(good)["params"]["flags"]["variant_false"] == ["-debug"]
    for bad in ({"threads": {**MANIFEST["params"]["threads"], "variant": True}},
                {"flags": {**flags, "variant_false": ["-zzz"]}},
                {"variant": MANIFEST["params"]["threads"]}):
        with pytest.raises(ValidationException):
            validate_manifest({**good, "params": {**good["params"], **bad}})


# ── nome e identita' ─────────────────────────────────────────────────────────


def test_empty_name_is_derivatives_tool_for_defaults_else_a_fingerprint(toy, server, owner, mri_session):
    ses, _ = mri_session
    for params in ({}, {"threads": 4}, {"level": "low"}):  # default espliciti o senza effetto sul risultato
        plan = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, **params))
        assert (plan["variant"], plan["folder"]) == (None, f"derivatives/{TOOL}")
    other = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, level="high"))
    assert other["variant"] and other["folder"] == f"derivatives/{TOOL}-{other['variant']}"


def test_default_run_writes_derivatives_tool(toy, server, owner, mri_session):
    ses, _ = mri_session
    launched, _ = _complete(server, owner, ses)
    assert launched["folder"] == f"derivatives/{TOOL}"
    folder = _path("derivatives", TOOL)
    assert folder["diademaVariant"]["name"] == "-" and folder["diademaVariant"]["version"] == "1.0.0"
    assert "variant" not in Folder().load(ses["_id"], force=True)["diadema"][TOOL]
    desc = json.loads(_text(folder, "dataset_description.json"))
    assert desc["GeneratedBy"][0]["Description"].startswith("Default parameters:")
    assert _run(server, owner, ses, tool=TOOL).json["extra"]["code"] == "results_exist"
    assert _batch(server, owner, ses)["targets"][0]["message"] == "already completed (skipCompleted)"
    assert _group_input(Folder().findOne({"name": "BIDSDataset"}), TOOL, None) == (None, TOOL)


def _derivative_folder(owner, name):
    cur = Folder().findOne({"name": "BIDSDataset"})
    for part in ("derivatives", name):
        cur = Folder().createFolder(cur, part, creator=owner, reuseExisting=True)
    Item().createItem("dataset_description.json", owner, cur, reuseExisting=True)
    return cur


def _default_hash():
    return variants.default_name(rest._manifest(TOOL)["params"],
                                 lambda values: rest._generic_param_values(TOOL, values))


def _plan(server, owner, ses, **params):
    plan = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, **params))
    return plan["variant"], plan["folder"]


def test_default_run_after_a_default_changed_in_the_manifest(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses)
    approved = Setting().get(PluginSettings.TOOL_MANIFESTS)
    approved[TOOL]["params"]["level"]["default"] = "high"
    Setting().set(PluginSettings.TOOL_MANIFESTS, approved)
    new = _default_hash()
    assert _plan(server, owner, ses) == (new, f"derivatives/{TOOL}-{new}")  # niente 400, niente miscuglio
    _ok(_run(server, owner, ses, tool=TOOL))


def test_default_run_leaves_a_foreign_derivative_alone(toy, server, owner, mri_session):
    """derivatives/<tool> caricata dalla CLI (senza diademaVariant): non ci si scrive."""
    ses, _ = mri_session
    foreign = _derivative_folder(owner, TOOL)
    old = _default_hash()
    launched, _ = _complete(server, owner, ses)
    assert launched["folder"] == f"derivatives/{TOOL}-{old}"
    assert not Folder().findOne({"parentId": foreign["_id"]})
    assert "diademaVariant" not in Folder().load(foreign["_id"], force=True)


def test_default_run_stays_on_an_existing_fingerprint_folder(toy, server, owner, mri_session):
    """Risultati di prima di #96 in derivatives/<tool>-<impronta>: non si dividono su due cartelle."""
    ses, _ = mri_session
    old = _default_hash()
    _complete(server, owner, ses, variant=old)
    assert _plan(server, owner, ses) == (old, f"derivatives/{TOOL}-{old}")
    dry = _batch(server, owner, ses, dryRun=True)
    assert dry["targets"][0]["message"] == "already completed (skipCompleted)"


def test_session_completed_before_variants_is_not_repeated_by_a_batch(toy, server, owner, mri_session):
    ses, _ = mri_session
    _derivative_folder(owner, TOOL)
    Folder().update({"_id": ses["_id"]}, {"$set": {f"diadema.{TOOL}.status": "completed"}}, multi=False)
    dry = _batch(server, owner, ses, dryRun=True)
    assert (dry["wouldQueue"], dry["targets"][0]["code"]) == (0, "legacy_results")
    assert _batch(server, owner, ses, skipCompleted=False, dryRun=True)["wouldQueue"] == 1
    resp = _run(server, owner, ses, tool=TOOL, force=True)
    assert resp.status == "409 Conflict" and resp.json["extra"]["legacy"]["folder"] == f"derivatives/{TOOL}"
    assert _batch(server, owner, ses, {"variant": "seed42"})["queued"] == 1


def test_default_run_case_clash_says_what_to_do(toy, server, owner, mri_session):
    _derivative_folder(owner, TOOL.upper())
    resp = _run(server, owner, mri_session[0], tool=TOOL)
    assert resp.status == "400 Bad Request" and "set a variant name" in resp.json["message"]


def test_upload_recreates_a_removed_variant_folder_with_its_identity(toy, server, owner, mri_session):
    ses, _ = mri_session
    launched = _ok(_run(server, owner, ses, tool=TOOL))
    claim = _claim(server, "w1", caps=(TOOL,)).json
    Folder().remove(_path("derivatives", TOOL))
    _ok(_upload(server, claim))
    assert _path("derivatives", TOOL)["diademaVariant"]["name"] == "-" and launched["folder"]


def test_dry_run_writes_nothing(toy, server, owner, mri_session):
    ses, _ = mri_session
    out = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, variant="mine"))
    assert out["dryRun"] and out["existing"] is None and out["rootName"] == "BIDSDataset"
    assert not list(Job().find({})) and _path("derivatives") is None


@pytest.mark.parametrize("name", ["a-b", "a/b", "..", "x" * 33])
def test_invalid_variant_name_is_400(toy, server, owner, mri_session, name):
    assert _run(server, owner, mri_session[0], tool=TOOL, variant=name).status == "400 Bad Request"


def test_name_reused_with_other_parameters_is_400_and_says_why(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="mine", n_iter=5)
    resp = _run(server, owner, ses, tool=TOOL, variant="mine", level="high", replace=True)
    assert resp.status == "400 Bad Request"
    message = resp.json["message"]
    assert "level: low in the variant, high requested" in message and "owner" in message
    assert str(owner["_id"]) in message and "n_iter" not in message


def test_name_only_reuses_the_parameters_of_the_variant(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="mine", n_iter=5, verbose=True)
    launched = _ok(_run(server, owner, ses, tool=TOOL, variant="mine", replace=True))
    params = job_kwargs(Job().load(launched["job_id"], force=True))["params"]
    assert params["n_iter"] == 5 and params["verbose"] is True


def test_another_tool_version_is_refused(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="mine")
    launched = _ok(_run(server, owner, ses, tool=TOOL, variant="mine", replace=True))
    claim = _claim(server, "w1", caps=(TOOL,)).json
    assert claim["job"]["kwargs"]["tool_version"] == "1.0.0"  # il worker si ferma da solo
    resp = _upload(server, claim, version="2.0.0", body=b"new")
    assert resp.status == "409 Conflict" and "new variant name" in resp.json["message"]
    assert _derivative_item("mine")["diademaProvenance"]["jobId"] != launched["job_id"]


# ── sostituzione ─────────────────────────────────────────────────────────────


def test_relaunch_over_results_needs_replace(toy, server, owner, mri_session):
    ses, _ = mri_session
    launched, job_id = _complete(server, owner, ses)
    resp = _run(server, owner, ses, tool=TOOL, force=True)  # force non basta
    assert resp.status == "409 Conflict"
    extra = resp.json["extra"]
    assert extra["code"] == "results_exist" and extra["variant"] is None
    assert extra["existing"]["jobs"][0]["jobId"] == job_id and extra["existing"]["modified"] == 0
    assert _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))["existing"]["files"] == 1
    _ok(_run(server, owner, ses, tool=TOOL, replace=True))


def test_manual_edits_are_reported(toy, server, owner, mri_session):
    ses, _ = mri_session
    launched, _ = _complete(server, owner, ses)
    folder = _path("derivatives", TOOL, "sub-001", "ses-01", "anat")
    File().createLinkFile("edit.txt", Item().createItem("edit.txt", owner, folder), "item",
                          "http://example.invalid/x", owner)
    resp = _run(server, owner, ses, tool=TOOL)
    assert resp.json["extra"]["existing"]["modified"] == 1 and "manual edits" in resp.json["message"]


def test_other_variant_keeps_the_old_one(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="one")
    _complete(server, owner, ses, variant="two", level="high")
    assert _derivative_item("one") and _derivative_item("two")


def _batch(server, user, ses, params=None, **body):
    root = Folder().findOne({"name": "BIDSDataset"})
    return _ok(server.request(
        path=f"/bids_hive/batch/run/{TOOL}", method="POST", user=user, type="application/json",
        body=json.dumps({"rootFolderId": str(root["_id"]), "targets": [{"folderId": str(ses["_id"])}],
                         "params": params or {}, **body}), exception=True))


def test_batch_skips_existing_results_and_skip_completed_is_per_variant(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="one")

    assert _batch(server, owner, ses, {"variant": "one"})["targets"][0]["message"].startswith("already completed")
    out = _batch(server, owner, ses, {"variant": "one"}, skipCompleted=False)
    target = out["targets"][0]
    assert out["queued"] == 0 and target["code"] == "results_exist" and "replace=true" in target["message"]
    dry = _batch(server, owner, ses, {"variant": "one"}, skipCompleted=False, dryRun=True)
    assert (dry["wouldQueue"], dry["wouldSkip"], dry["replaces"]) == (0, 1, 0) and "batch_id" not in dry
    assert dry["variantExists"] and dry["parameters"]["level"] == "low"
    replacing = _batch(server, owner, ses, {"variant": "one"}, skipCompleted=False, dryRun=True, replace=True)
    assert (replacing["wouldQueue"], replacing["replaces"]) == (1, 1)
    new = _batch(server, owner, ses, {"variant": "two", "level": "high"}, dryRun=True)
    assert new["wouldQueue"] == 1 and not new["variantExists"]
    assert _batch(server, owner, ses, {"variant": "one"}, skipCompleted=False, replace=True)["queued"] == 1
    busy = _batch(server, owner, ses, {"variant": "two", "level": "high"}, dryRun=True)
    assert (busy["wouldQueue"], busy["wouldSkip"]) == (0, 1) and busy["targets"][0]["activeJobId"]


def test_variant_names_collide_ignoring_case(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="Mine")
    resp = _run(server, owner, ses, tool=TOOL, variant="mine")
    assert resp.status == "400 Bad Request" and f"{TOOL}-Mine" in resp.json["message"]


def test_write_lost_on_the_variant_folder_is_403(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="mine")
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    Folder().setUserAccess(_path("derivatives", f"{TOOL}-mine"), owner, level=AccessType.READ, save=True)
    assert _run(server, owner, ses, tool=TOOL, variant="mine", replace=True).status == "403 Forbidden"


def test_folder_not_created_by_the_server_is_refused(toy, server, owner, mri_session):
    ses, _ = mri_session
    cur = Folder().findOne({"name": "BIDSDataset"})
    for name in ("derivatives", f"{TOOL}-mine"):
        cur = Folder().createFolder(cur, name, creator=owner, reuseExisting=True)
    Item().createItem("dataset_description.json", owner, cur)
    resp = _run(server, owner, ses, tool=TOOL, variant="mine")
    assert resp.status == "400 Bad Request" and "not created by BIDS Hive" in resp.json["message"]


def test_provenance_needs_read_access(toy, server, owner, outsider, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses, variant="mine")
    resp = server.request(path=f"/item/{_derivative_item('mine')['_id']}", user=outsider)
    assert resp.status == "403 Forbidden" and "diademaProvenance" not in resp.json


def test_empty_item_of_a_failed_upload_is_not_a_result(toy, server, owner, mri_session):
    ses, _ = mri_session
    launched, _ = _complete(server, owner, ses)
    folder = _path("derivatives", TOOL, "sub-001", "ses-01", "anat")
    Item().createItem("broken.nii.gz", owner, folder)
    existing = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))["existing"]
    assert (existing["files"], existing["modified"]) == (1, 0)


def test_group_analysis_chooses_the_variant(server, owner):
    root = Folder().createFolder(owner, "Grp", parentType="user", creator=owner)
    top = Folder().createFolder(root, "derivatives", creator=owner)

    def derivative(name, variant=None):
        folder = Folder().createFolder(top, name, creator=owner)
        Item().createItem("dataset_description.json", owner, folder)
        if variant:
            Folder().update({"_id": folder["_id"]},
                            {"$set": {"diademaVariant": {"tool": "mriqc", "name": variant}}}, multi=False)

    assert _group_input(root, "mriqc", None) == (None, "mriqc")
    derivative("mriqc")
    assert _group_input(root, "mriqc", None) == (None, "mriqc")
    derivative("mriqc-a", "a")
    with pytest.raises(RestException, match=r"\(-, a; '-' is derivatives/mriqc\)"):
        _group_input(root, "mriqc", None)
    assert _group_input(root, "mriqc", "-") == (None, "mriqc")
    assert _group_input(root, "mriqc", "a") == ("a", "mriqc-a")
    with pytest.raises(RestException, match="No results"):
        _group_input(root, "mriqc", "zz")


# ── provenienza e descrizione del dataset ────────────────────────────────────


def test_provenance_on_items_file_and_description(toy, server, owner, mri_session):
    ses, files = mri_session
    File().update({"_id": files["T1w"][1]["_id"]}, {"$set": {"sha512": "ab" * 64}})
    _, first = _complete(server, owner, ses, variant="mine", threads=4)
    item = _derivative_item("mine")
    prov = item["diademaProvenance"]
    assert prov["jobId"] == first and "userId" not in prov and prov["worker"] == "w1"
    assert prov["tool"] == TOOL and prov["toolVersion"] == "1.0.0" and prov["variant"] == "mine"
    assert prov["requested"] == {"threads": "4"} and prov["effective"]["params"]["threads"] == 4
    assert {"fileId": str(files["T1w"][1]["_id"]), "sha512": "ab" * 64} in prov["sources"]
    assert prov["started"] and prov["uploaded"] and prov["finished"] and "replaces" not in prov
    seen = server.request(path=f"/item/{item['_id']}", user=owner).json
    assert seen["diademaProvenance"]["jobId"] == first

    pipeline = _path("derivatives", f"{TOOL}-mine")
    logs = _path("derivatives", f"{TOOL}-mine", "logs")
    text = _text(logs, f"sub-001_ses-01_{TOOL}-{first}_provenance.json")
    record = json.loads(text)
    assert record["jobId"] == first and record["outputs"][0]["itemId"] == str(item["_id"])
    assert "owner" not in text and "@" not in text
    assert "logs/" in _text(pipeline, ".bidsignore").splitlines()

    desc = json.loads(_text(pipeline, "dataset_description.json"))
    generated = desc["GeneratedBy"][0]
    assert generated["Version"] == "1.0.0" and '"level": "low"' in generated["Description"]
    assert "threads" not in generated["Description"] and desc["DatasetLinks"] == {"raw": "../.."}

    _, second = _complete(server, owner, ses, variant="mine", replace=True)
    assert _derivative_item("mine")["diademaProvenance"]["replaces"] == first
    session = Folder().load(ses["_id"], force=True)["diadema"][TOOL]
    assert session["variant"] == "mine" and session["job_id"] == second


def test_cohort_exports_the_variant_column(server, owner):
    from girder_bids_hive.cohort import COLUMNS

    assert "variant_mriqc" in COLUMNS
    ses, _ = _make_session(owner)
    Folder().update({"_id": ses["_id"]}, {"$set": {"diadema.mriqc.variant": "abc"}}, multi=False)
    resp = server.request(path="/bids_hive/cohort", user=owner)
    assert {row["variant_mriqc"] for row in _ok(resp)["rows"]} == {"abc"}


def test_case_clash_does_not_reveal_the_name_without_write(toy, server, owner, outsider, mri_session):
    """#56b: chi ha sola READ e indovina una variante a meno delle maiuscole non ne riceve il nome."""
    ses, _ = mri_session
    _complete(server, owner, ses, variant="Mine")
    root = Folder().findOne({"name": "BIDSDataset"})
    for folder in [root, *_subfolders(root)]:
        Folder().setUserAccess(folder, outsider, level=AccessType.READ, save=True)
    resp = _run(server, outsider, ses, tool=TOOL, variant="mine", dryRun=True)
    assert resp.status == "403 Forbidden", resp.json
    assert "Mine" not in resp.json["message"]


def _subfolders(folder):
    for child in Folder().find({"parentId": folder["_id"], "parentCollection": "folder"}):
        yield child
        yield from _subfolders(child)


def test_cancel_removes_the_empty_variant_folder_only(toy, server, owner, mri_session):
    """Annullo prima di ogni risultato: niente dataset derivato vuoto; con file o altri job attivi la cartella resta."""
    ses = mri_session[0]
    root = Folder().findOne({"name": "BIDSDataset"})
    other = root
    for name in ("sub-002", "ses-01"):
        other = Folder().createFolder(other, name, creator=owner)
    anat = Folder().createFolder(other, "anat", creator=owner)
    _add_item(anat, owner, "sub-002_ses-01_T1w.nii.gz")

    def launch(session):
        return Job().load(_ok(_run(server, owner, session, TOOL))["job_id"], force=True)

    def variant_dir(job):
        return _path("derivatives", TOOL)  # solo default

    first, second = launch(ses), launch(other)
    Job().cancelJob(first)
    assert variant_dir(second)  # il job di un'altra sessione la aspetta ancora
    Job().cancelJob(second)
    assert not variant_dir(second)

    third = launch(ses)
    Item().createItem("kept.txt", owner, variant_dir(third))
    Job().cancelJob(third)
    assert variant_dir(third)


def test_batch_status_returns_the_resolved_variant_and_skip_code(toy, server, owner, mri_session):
    ses, _ = mri_session

    def status(params):
        out = _batch(server, owner, ses, params)
        return _ok(server.request(path=f"/bids_hive/batch/{out['batch_id']}/status", user=owner))

    named = status({"variant": "one"})
    assert named["variant"] == "one" and "code" not in named["targets"][0]
    Job().cancelJob(Job().load(named["targets"][0]["jobId"], force=True))
    assert status({})["variant"] is None  # solo default: derivatives/<tool>
    Job().cancelJob(Job().findOne({"status": {"$ne": JobStatus.CANCELED}}))
    _derivative_folder(owner, TOOL)  # prima delle varianti: senza diademaVariant
    Folder().update({"_id": ses["_id"]}, {"$set": {f"diadema.{TOOL}.status": "completed"},
                                          "$unset": {f"diadema.{TOOL}.variant": ""}}, multi=False)
    skipped = status({})
    assert skipped["variant"] and skipped["targets"][0]["code"] == "legacy_results"


def test_dry_run_says_why_the_destination_is_not_the_tool_folder(toy, server, owner, mri_session):
    ses, _ = mri_session
    plain = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))
    assert "destinationReason" not in plain
    assert _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, level="high"))["destinationReason"] == \
        "parameters differ from the defaults"
    assert "'one'" in _ok(_run(server, owner, ses, tool=TOOL, dryRun=True, variant="one"))["destinationReason"]

    _derivative_folder(owner, TOOL)  # senza diademaVariant: CLI o prima delle varianti
    single = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))
    assert "was not registered by BIDS Hive" in single["destinationReason"]
    batch = _batch(server, owner, ses, dryRun=True)
    assert batch["destinationReason"] == batch["targets"][0]["destinationReason"] == single["destinationReason"]


def test_dry_run_reason_after_a_default_changed(toy, server, owner, mri_session):
    ses, _ = mri_session
    _complete(server, owner, ses)
    approved = Setting().get(PluginSettings.TOOL_MANIFESTS)
    approved[TOOL]["params"]["level"]["default"] = "high"
    Setting().set(PluginSettings.TOOL_MANIFESTS, approved)
    plan = _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))
    assert plan["destinationReason"] == f"derivatives/{TOOL} is registered with different parameters"


def test_dry_run_lists_inputs_and_the_sessions_that_will_run(toy, server, owner, mri_session):
    ses, files = mri_session
    name = files["T1w"][1]["name"]
    assert {"role": "T1w", "files": [name]} in _ok(_run(server, owner, ses, tool=TOOL, dryRun=True))["selected"]
    out = _batch(server, owner, ses, dryRun=True)  # il client manda solo l'id: il percorso lo mette il server
    target = out["targets"][0]
    assert (target["dispatch"], target["path"]) == ("would_queue", "sub-001/ses-01")
    assert {"role": "T1w", "files": [name]} in target["selected"]
    launched = _batch(server, owner, ses)
    assert "selected" not in launched["targets"][0]


def test_old_empty_fingerprint_folders_are_removed_on_cancel(toy, server, owner, mri_session):
    """Prenotazioni delle versioni precedenti (senza `ownFolder`): via solo se del tutto vuote."""
    ses, _ = mri_session

    def leftover(suffix, **doc):
        cur = Folder().findOne({"name": "BIDSDataset"})
        for part in ("derivatives", f"{TOOL}-{suffix}"):
            cur = Folder().createFolder(cur, part, creator=owner, reuseExisting=True)
        Folder().update({"_id": cur["_id"]}, {"$set": {"diademaVariant": {
            "tool": TOOL, "name": suffix, "params": {}, **doc}}}, multi=False)
        return cur

    empty, with_item = leftover("0000aaaa"), leftover("0000bbbb")
    with_folder, named, new_code = leftover("0000cccc"), leftover("mine"), leftover("0000dddd", ownFolder=False)
    Item().createItem("kept.txt", owner, with_item)
    Folder().createFolder(with_folder, "sub-001", creator=owner)
    job = _ok(_run(server, owner, ses, tool=TOOL))["job_id"]
    Job().cancelJob(Job().load(job, force=True))
    assert not Folder().load(empty["_id"], force=True)
    assert all(Folder().load(f["_id"], force=True) for f in (with_item, with_folder, named, new_code))


def test_batch_is_not_done_while_a_job_is_still_running(toy, server, owner, mri_session):
    """I risultati chiudono la cartella prima che il worker chiuda il job (#98)."""
    ses, _ = mri_session
    out = _batch(server, owner, ses)
    job_id = out["targets"][0]["jobId"]
    claim = _claim(server, "w1", caps=(TOOL,)).json
    _ok(_upload(server, claim))
    item = claim["job"]["kwargs"]["inputs"][0]["item_id"]
    _ok(_results(server, job_id, claim["jobToken"], {"results": {}, "items": {item: {}}}))

    def status():
        return _ok(server.request(path=f"/bids_hive/batch/{out['batch_id']}/status", user=owner))

    early = status()
    assert (early["done"], early["targets"][0]["status"]) == (False, "running")
    Job().updateJob(Job().load(job_id, force=True), status=JobStatus.SUCCESS)
    late = status()
    assert (late["done"], late["targets"][0]["status"]) == (True, "completed")
