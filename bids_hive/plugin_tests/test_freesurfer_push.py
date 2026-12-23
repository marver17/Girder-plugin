"""
FreeSurfer recon-all sul worker push con manifest: switch Celery -> push solo con manifest approvato,
parametri a flag chiusi, input per ruolo, caricamento della subjects dir del soggetto.

Il manifest e' quello vero del worker (`hive-worker/hive_worker/manifests/freesurfer.yaml`).
Solo dati sintetici.
"""

import copy
import json
from pathlib import Path

import pytest
import yaml

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from girder.exceptions import ValidationException
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.setting import Setting
from girder_jobs.models.job import Job

from girder_bids_hive.manifest import public_view, validate_manifest
from girder_bids_hive.settings import PluginSettings

from .test_batch import _run_batch
from .test_pull_jobs import _claim, _expire_lease, _key_token, _make_worker, _worker_api_url, outsider  # noqa: F401
from .test_pull_results import _child, _content, _dataset_root, _results, _walk  # noqa: F401
from .test_pull_switch import (  # noqa: F401
    _add_item,
    _assetstore,
    _only_job,
    _run,
    mri_session,
    no_dispatch,
    owner,
)

YAML = Path(__file__).resolve().parents[2] / "hive-worker/hive_worker/manifests/freesurfer.yaml"


def _manifest():
    return yaml.safe_load(YAML.read_text())


@pytest.fixture
def approved(server):
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"freesurfer": _manifest()})


def _fs(server, owner, folder, **params):
    return _run(server, owner, folder, tool="freesurfer", **params)


# ── schema ───────────────────────────────────────────────────────────────────


def test_real_manifest_is_valid_revalidates_and_exposes_cli():
    once = validate_manifest(_manifest(), "freesurfer")
    assert validate_manifest(copy.deepcopy(once), "freesurfer") == once
    assert public_view(once)["cli"] == "recon-all"
    assert once["inputs"]["mode"] == "roles" and once["results"]["tree"]["summary"] == "freesurfer_stats"


def test_cli_is_optional():
    m = _manifest()
    del m["cli"]
    assert "cli" not in public_view(validate_manifest(m, "freesurfer"))


def _set(path, value):
    def change(m):
        for key in path[:-1]:
            m = m[key]
        m[path[-1]] = value

    return change


@pytest.mark.parametrize("change", [
    _set(("cli",), "Recon-all"),
    _set(("cli",), "rm -rf"),
    _set(("cli",), 3),
    _set(("params", "parallel", "flag"), "-x; ls"),
    _set(("params", "parallel", "flag"), "--a=b"),
    _set(("params", "openmp", "flag"), "openmp"),
    _set(("params", "directive", "default"), "-nope"),
    _set(("params", "directive", "values"), ["-all", "/etc/passwd"]),
    _set(("params", "directive", "values"), ["-all", "all"]),
    _set(("params", "directive", "as_flag"), False),
    _set(("params", "directive", "flag"), "-d"),
    _set(("params", "hemi", "values"), ["-lh"]),
    _set(("params", "flags", "allowed"), ["-a b"]),
    _set(("params", "flags", "default"), ["-nope"]),
    _set(("params", "parallel", "optional"), "yes"),
    _set(("command",), ["recon-all", "{openmp}"]),
    _set(("inputs", "roles", "t1w", "flag"), "i"),
    _set(("inputs", "roles", "t1w", "max"), 0),
    _set(("inputs", "roles", "t2w", "auto"), 2),
    _set(("inputs", "roles", "t1w", "auto"), 0),
    _set(("results", "tree", "require_summary"), ["all"]),
    _set(("inputs", "roles", "t1w", "after"), "x y"),
    _set(("inputs", "roles", "t1w", "path"), "/etc"),
    _set(("inputs", "resume", "skip_roles"), ["nope"]),
    _set(("results", "tree", "exclude"), ["../*"]),
    _set(("results", "tree", "max_mb"), 10 ** 9),
])
def test_invalid_manifest_is_rejected(change):
    m = _manifest()
    change(m)
    with pytest.raises(ValidationException):
        validate_manifest(m, "freesurfer")


def test_flag_param_without_optional_needs_default():
    m = _manifest()
    del m["params"]["openmp"]["default"]
    with pytest.raises(ValidationException):
        validate_manifest(m, "freesurfer")


# ── switch e lancio ──────────────────────────────────────────────────────────


def test_without_manifest_freesurfer_stays_on_celery(server, owner, mri_session, no_dispatch):
    assert _fs(server, owner, mri_session[0]).status == "200 OK"
    job = Job().findOne({})
    assert job.get("handler") != "diadema_pull"
    kw = no_dispatch[0]["kwargs"]
    assert [kw[k] for k in ("timeout", "directive", "hemi", "openmp_threads", "no_isrunning", "mprage",
                            "keep_subjects_dir")] == [14400, "-all", "both", 4, True, False, False]


def test_run_creates_pull_job_with_roles(approved, server, owner, mri_session, no_dispatch):
    ses, files = mri_session
    resp = _fs(server, owner, ses)
    assert resp.status == "200 OK", resp.json
    assert no_dispatch == []
    job = _only_job()
    assert job["handler"] == "diadema_pull" and job["type"] == "diadema_freesurfer"
    assert job["diademaCaps"] == ["freesurfer"]
    kw = job["kwargs"]
    assert kw["tree"] is True and kw["session_id"] == str(ses["_id"])
    assert kw["timeout"] == _manifest()["params"]["timeout"]["default"]
    assert [(i["role"], i["file_id"]) for i in kw["inputs"]] == [
        (role, str(files[mod][1]["_id"])) for role, mod in (("t1w", "T1w"), ("t2w", "T2w"))
    ]  # FLAIR mai in automatico
    p = kw["params"]
    assert p["directive"] == "-all" and p["openmp"] == 4 and p["no_isrunning"] is True
    assert p["flags"] == [] and "hemi" not in p


def test_legacy_route_params_map_to_the_manifest(approved, server, owner, mri_session):
    resp = _fs(server, owner, mri_session[0], directive="-autorecon1", hemi="lh", openmpThreads=8,
               mprage=True, wsatlas=True, deface=True, noIsrunning=False, keepSubjectsDir=True, fsTimeout=7200)
    assert resp.status == "200 OK", resp.json
    kw = _only_job()["kwargs"]
    assert kw["timeout"] == 7200
    p = kw["params"]
    assert (p["directive"], p["hemi"], p["openmp"]) == ("-autorecon1", "lh", 8)
    assert p["mprage"] and p["wsatlas"] and p["deface"] and p["keep_subject_dir"]
    assert p["no_isrunning"] is False


def test_manifest_params_and_flags(approved, server, owner, mri_session):
    resp = _fs(server, owner, mri_session[0], openmp=2, parallel=True, three_t=True, flags='["-qcache", "-bigventricles"]')
    assert resp.status == "200 OK", resp.json
    p = _only_job()["kwargs"]["params"]
    assert p["openmp"] == 2 and p["parallel"] and p["three_t"]
    assert sorted(p["flags"]) == ["-bigventricles", "-qcache"]


@pytest.mark.parametrize("params", [
    {"flags": '["-qcache", "-expert"]'},
    {"flags": '["-qcache"'},
    {"flags": '{"-qcache": 1}'},
    {"flags": "-qcache; rm -rf /"},
    {"directive": "-make"},
    {"extraFlags": "-cw256"},
    {"openmp": 1000},
])
def test_values_outside_the_manifest_are_400(approved, server, owner, mri_session, params):
    ses = mri_session[0]
    resp = _fs(server, owner, ses, **params)
    assert resp.status.startswith("40"), resp.json
    assert Job().findOne({}) is None
    assert not (Folder().load(ses["_id"], force=True).get("diadema") or {}).get("freesurfer")


def test_extra_flags_of_an_admin_are_rejected_on_push(approved, server, owner, mri_session):
    from girder.models.user import User

    User().update({"_id": owner["_id"]}, {"$set": {"admin": True}})
    resp = _fs(server, User().load(owner["_id"], force=True), mri_session[0], extraFlags="-cw256")
    assert resp.status.startswith("400") and "flags" in resp.json["message"]


def test_file_overrides_win_over_auto_detection(approved, server, owner, mri_session):
    ses, files = mri_session
    anat = Folder().findOne({"name": "anat", "parentId": ses["_id"]})
    _, second = _add_item(anat, owner, "sub-001_ses-01_run-2_T1w.nii.gz")
    assert _fs(server, owner, ses, t1wFileId=second["_id"], flairFileId=files["PDw"][1]["_id"]).status == "200 OK"
    inputs = _only_job()["kwargs"]["inputs"]
    assert [i["file_id"] for i in inputs if i["role"] == "t1w"] == [str(second["_id"])]
    assert [i["file_id"] for i in inputs if i["role"] == "flair"] == [str(files["PDw"][1]["_id"])]


def _anat(ses, owner, name):
    anat = Folder().findOne({"name": "anat", "parentId": ses["_id"]})
    return _add_item(anat, owner, name)


def _picked():
    return [(i["role"], i["file_id"]) for i in _only_job()["kwargs"]["inputs"]]


def test_default_is_one_t1w_without_contrast(approved, server, owner, mri_session):
    ses, files = mri_session
    _anat(ses, owner, "sub-001_ses-01_ce-gad_T1w.nii.gz")  # primo per nome, ma col contrasto
    _anat(ses, owner, "sub-001_ses-01_run-2_T1w.nii.gz")
    assert _fs(server, owner, ses).status == "200 OK"
    assert [f for r, f in _picked() if r == "t1w"] == [str(files["T1w"][1]["_id"])]


def test_t1w_override_accepts_a_list(approved, server, owner, mri_session):
    ses, files = mri_session
    _, ce = _anat(ses, owner, "sub-001_ses-01_ce-gad_T1w.nii.gz")
    ids = f'{files["T1w"][1]["_id"]},{ce["_id"]}'
    assert _fs(server, owner, ses, t1wFileId=ids).status == "200 OK"
    assert [f for r, f in _picked() if r == "t1w"] == ids.split(",")


def test_flair_override_replaces_the_automatic_t2(approved, server, owner, mri_session):
    ses, files = mri_session
    assert _fs(server, owner, ses, flairFileId=files["FLAIR"][1]["_id"]).status == "200 OK"
    assert [r for r, _ in _picked()] == ["t1w", "flair"]


def test_t2_and_flair_together_are_400(approved, server, owner, mri_session):
    ses, files = mri_session
    resp = _fs(server, owner, ses, t2wFileId=files["T2w"][1]["_id"], flairFileId=files["FLAIR"][1]["_id"])
    assert resp.status.startswith("400") and "T2" in resp.json["message"]
    ids = ",".join(str(files[m][1]["_id"]) for m in ("T1w", "T2w", "FLAIR"))
    assert _fs(server, owner, ses, selectedFileIds=ids).status.startswith("400")


def test_selected_files_are_used_or_refused(approved, server, owner, mri_session):
    ses, files = mri_session
    t1, flair, bold = (str(files[m][1]["_id"]) for m in ("T1w", "FLAIR", "bold"))
    resp = _fs(server, owner, ses, selectedFileIds=f"{t1},{bold}")
    assert resp.status.startswith("400") and bold in resp.json["message"]
    assert _fs(server, owner, ses, selectedFileIds=f"{t1},{flair}").status == "200 OK"
    assert _picked() == [("t1w", t1), ("flair", flair)]


def test_more_selected_files_than_a_role_takes_is_400(approved, server, owner, mri_session):
    ses, files = mri_session
    _, second = _anat(ses, owner, "sub-001_ses-01_run-2_T2w.nii.gz")
    ids = f'{files["T1w"][1]["_id"]},{files["T2w"][1]["_id"]},{second["_id"]}'
    assert _fs(server, owner, ses, selectedFileIds=ids).status.startswith("400")


def test_override_list_is_refused_on_celery(server, owner, mri_session, no_dispatch):
    ses, files = mri_session
    ids = f'{files["T1w"][1]["_id"]},{files["T2w"][1]["_id"]}'
    assert _fs(server, owner, ses, t1wFileId=ids).status.startswith("400")
    assert no_dispatch == []


@pytest.mark.parametrize("params", [{"subjectsDir": "/data/diadema/x"}, {"outputBaseDir": "/data/diadema/x"}])
def test_server_side_folders_are_400_on_push(approved, server, owner, mri_session, params):
    resp = _fs(server, owner, mri_session[0], **params)
    assert resp.status.startswith("400") and next(iter(params)) in resp.json["message"]


def test_route_defaults_do_not_override_the_manifest(server, owner, mri_session):
    m = _manifest()
    for name in ("mprage", "wsatlas", "deface", "keep_subject_dir", "parallel"):
        m["params"][name]["default"] = True
    m["params"]["directive"]["default"] = "-autorecon1"
    m["params"]["openmp"]["default"] = 6
    m["params"]["no_isrunning"]["default"] = False
    Setting().set(PluginSettings.TOOL_MANIFESTS, {"freesurfer": m})
    assert _fs(server, owner, mri_session[0]).status == "200 OK"
    p = _only_job()["kwargs"]["params"]
    assert p["mprage"] and p["wsatlas"] and p["deface"] and p["keep_subject_dir"]
    assert (p["directive"], p["openmp"], p["no_isrunning"]) == ("-autorecon1", 6, False)


def test_missing_t1w_is_400(approved, server, owner, mri_session):
    ses, files = mri_session
    Item().remove(files["T1w"][0])
    resp = _fs(server, owner, ses)
    assert resp.status.startswith("400") and "T1w" in resp.json["message"]


def test_batch_uses_the_push_job(approved, server, owner, mri_session, no_dispatch):
    ses = mri_session[0]
    resp = _run_batch(server, owner, "freesurfer", _dataset_root(), [{"folderId": str(ses["_id"])}],
                      params={"flags": ["-qcache"], "openmp": 2})
    assert resp.status == "200 OK" and resp.json["queued"] == 1, resp.json
    assert no_dispatch == [] and _only_job()["kwargs"]["params"]["flags"] == ["-qcache"]


def test_catalog_exposes_what_the_client_needs(approved, server, owner):
    m = server.request(path="/bids_hive/tools", user=owner).json["freesurfer"]
    assert (m["cli"], m["level"]) == ("recon-all", "session") and "command" not in m
    assert m["params"]["openmp"]["flag"] == "-openmp" and m["params"]["hemi"]["optional"] is True
    assert m["params"]["flags"]["type"] == "flags" and "-parallel" in m["params"]["flags"]["allowed"]
    assert m["params"]["directive"]["type"] == "enum" and "-all" in m["params"]["directive"]["values"]


# ── caricamento della subjects dir ───────────────────────────────────────────


def _claimed(server, owner, ses):
    assert _fs(server, owner, ses).status == "200 OK"
    body = _claim(server, _key_token(_make_worker("fsworker")), caps=("freesurfer",)).json
    return body["job"]["_id"], body["jobToken"], body["job"]["kwargs"]


def _tree(server, job_id, token, name, path, datatype="tree"):
    return server.request(
        path=f"/bids_hive/job/{job_id}/derivative", method="POST", token=token,
        params={"name": name, "datatype": datatype, "path": path}, body=b"x",
        type="application/octet-stream", exception=True,
    )


def test_tree_upload_and_results(approved, server, owner, mri_session):
    ses = mri_session[0]
    job_id, token, kw = _claimed(server, owner, ses)
    for name, path in (("aparc+aseg.mgz", "mri"), ("aseg.stats", "stats"), ("talairach.xfm", "mri/transforms")):
        resp = _tree(server, job_id, token, name, path)
        assert resp.status == "200 OK", resp.json
    base = ["derivatives", "freesurfer", "sub-001_ses-01"]
    mri = _walk(_dataset_root(), base + ["mri"])
    assert Item().findOne({"folderId": mri["_id"], "name": "aparc+aseg.mgz"})
    assert _walk(_dataset_root(), base + ["mri", "transforms"])

    t1 = next(i for i in kw["inputs"] if i["role"] == "t1w")["item_id"]
    out = {"metrics": {"eTIV": 1.0}, "freesurfer_version": "8.1.0"}
    assert _results(server, job_id, token, {"results": out, "items": {t1: out}}).status == "200 OK"
    pipeline = _walk(_dataset_root(), base[:2])
    ignore = Item().findOne({"folderId": pipeline["_id"], "name": ".bidsignore"})
    assert "sub-*/" in _content(ignore).decode().split()


@pytest.mark.parametrize("name,path,datatype", [
    ("a.mgz", "../x", "tree"),
    ("a.mgz", "mri/..", "tree"),
    ("a.mgz", "/etc", "tree"),
    ("a.mgz", "a//b", "tree"),
    ("..", "mri", "tree"),
    ("a b", "mri", "tree"),
    ("a.mgz", "/".join("d" * 9), "tree"),
    ("sub-001_ses-01_T1w.json", "mri", "anat"),
])
def test_tree_upload_rejects_unsafe_paths(approved, server, owner, mri_session, name, path, datatype):
    job_id, token, _ = _claimed(server, owner, mri_session[0])
    assert _tree(server, job_id, token, name, path, datatype).status.startswith("400")
    assert _walk(_dataset_root(), ["derivatives"]) is None


def _run_tree_job(server, owner, ses, worker, uploads, tree_uploaded=True, finish=True, **params):
    """Un job: lancio, claim, upload dei file (nome, cartella) e risultati."""
    assert _fs(server, owner, ses, **params).status == "200 OK"
    body = _claim(server, worker, caps=("freesurfer",)).json
    job_id, token, kw = body["job"]["_id"], body["jobToken"], body["job"]["kwargs"]
    for name, path in uploads:
        assert _tree(server, job_id, token, name, path).status == "200 OK"
    if finish:
        t1 = next(i for i in kw["inputs"] if i["role"] == "t1w")["item_id"]
        out = {"tree_uploaded": tree_uploaded}
        assert _results(server, job_id, token, {"results": out, "items": {t1: out}}).status == "200 OK"


def _tree_content():
    root = _walk(_dataset_root(), ["derivatives", "freesurfer", "sub-001_ses-01"])
    out, todo = set(), [(root, "")]
    while todo:
        folder, rel = todo.pop()
        out |= {rel + i["name"] for i in Folder().childItems(folder)}
        todo += [(f, f"{rel}{f['name']}/") for f in Folder().find({"parentId": folder["_id"]})]
    return out


FIRST = [("old.mgz", "mri"), ("T1.mgz", "mri"), ("gone.label", "label")]


@pytest.mark.parametrize("second,expected", [
    ({}, {"mri/T1.mgz", "surf/lh.white"}),
    ({"finish": False}, {"mri/old.mgz", "mri/T1.mgz", "label/gone.label", "surf/lh.white"}),
    ({"tree_uploaded": False}, {"mri/old.mgz", "mri/T1.mgz", "label/gone.label", "surf/lh.white"}),
    ({"directive": "-autorecon2"}, {"mri/old.mgz", "mri/T1.mgz", "label/gone.label", "surf/lh.white"}),
])
def test_a_new_full_run_drops_the_previous_files(approved, server, owner, mri_session, second, expected):
    ses = mri_session[0]
    worker = _key_token(_make_worker("fsworker"))
    _run_tree_job(server, owner, ses, worker, FIRST)
    _run_tree_job(server, owner, ses, worker, [("T1.mgz", "mri"), ("lh.white", "surf")], force=True, **second)
    assert _tree_content() == expected


def _subject_folder(*names):
    return _walk(_dataset_root(), ["derivatives", "freesurfer", "sub-001_ses-01", *names])


def test_prune_keeps_hand_added_files_and_those_of_other_sessions(approved, server, owner, mri_session):
    """Solo gli item marcati dallo stesso tool e sessione si tolgono; nel log del job solo il conteggio."""
    ses = mri_session[0]
    worker = _key_token(_make_worker("fsworker"))
    _run_tree_job(server, owner, ses, worker, FIRST)
    _add_item(_subject_folder("mri"), owner, "brainmask.edit")
    _add_item(_subject_folder("label"), owner, "hand.label")
    other, _ = _add_item(_subject_folder("mri"), owner, "other.mgz")
    Item().update({"_id": other["_id"]}, {"$set": {"diademaTree": {"tool": "freesurfer", "sessionId": "e" * 24,
                                                                   "jobId": "f" * 24}}})
    _run_tree_job(server, owner, ses, worker, [("T1.mgz", "mri")], force=True)
    assert _tree_content() == {"mri/T1.mgz", "mri/brainmask.edit", "mri/other.mgz", "label/hand.label"}
    last = list(Job().find({}, sort=[("created", -1)], limit=1))[0]
    text = "".join(Job().load(last["_id"], force=True, includeLog=True).get("log") or [])
    assert "3 files" in text and "brainmask" not in text and "hand.label" not in text


def test_prune_needs_write_on_every_folder(approved, server, owner, mri_session):
    from girder.constants import AccessType
    from girder.models.user import User

    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    owner = User().load(owner["_id"], force=True)
    ses = mri_session[0]
    worker = _key_token(_make_worker("fsworker"))
    _run_tree_job(server, owner, ses, worker, FIRST)
    Folder().setUserAccess(_subject_folder("label"), owner, AccessType.READ, save=True)
    _run_tree_job(server, owner, ses, worker, [("T1.mgz", "mri")], force=True)
    assert _tree_content() == {"mri/T1.mgz", "label/gone.label"}


def test_files_of_a_requeued_attempt_are_pruned(approved, server, owner, mri_session):
    ses = mri_session[0]
    worker = _key_token(_make_worker("fsworker"))
    assert _fs(server, owner, ses).status == "200 OK"
    body = _claim(server, worker, caps=("freesurfer",)).json
    job_id = body["job"]["_id"]
    assert _tree(server, job_id, body["jobToken"], "partial.mgz", "mri").status == "200 OK"
    _expire_lease(Job().load(job_id, force=True))
    body = _claim(server, worker, caps=("freesurfer",)).json  # reaper, poi di nuovo lo stesso job
    assert body["job"]["_id"] == job_id
    assert _tree(server, job_id, body["jobToken"], "T1.mgz", "mri").status == "200 OK"
    t1 = next(i for i in body["job"]["kwargs"]["inputs"] if i["role"] == "t1w")["item_id"]
    out = {"tree_uploaded": True}
    assert _results(server, job_id, body["jobToken"], {"results": out, "items": {t1: out}}).status == "200 OK"
    assert _tree_content() == {"mri/T1.mgz"}
