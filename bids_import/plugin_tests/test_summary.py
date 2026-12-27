"""`summary` di GET /bids_import/datasets: conteggi, dimensioni, validazione, permessi e tempo. Dati sintetici."""
import time

import pytest
from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item

pytestmark = pytest.mark.plugin("bids_import")


def _folder(parent, name, admin, kind="folder"):
    return Folder().createFolder(parent, name, parentType=kind, creator=admin)


def _item(folder, name, admin, size, **extra):
    item = Item().createItem(name, admin, folder)
    Item().update({"_id": item["_id"]}, {"$set": {"size": size, **extra}})


def _dataset(coll, name, admin, **bids):
    root = _folder(coll, name, admin, "collection")
    bids = {"description": {"Name": name, "DatasetType": "raw"}, "isDerivative": False, **bids}
    Folder().update({"_id": root["_id"]}, {"$set": {"bids": bids}})
    return root


def _get(server, user, **params):
    resp = server.request(path="/bids_import/datasets", user=user, params=params)
    assert resp.status == "200 OK", resp.json
    return resp


@pytest.fixture
def study(people):
    """sub-01 con due sessioni, sub-02 senza sessioni, cartelle non grezze."""
    admin = people["admin"]
    root = _dataset(people["collection"], "study", admin)
    _item(root, "participants.tsv", admin, 1)
    sub1 = _folder(root, "sub-01", admin)
    for ses in ("ses-01", "ses-02"):
        anat = _folder(_folder(sub1, ses, admin), "anat", admin)
        _item(anat, f"sub-01_{ses}_T1w.nii.gz", admin, 100)
        _item(anat, f"sub-01_{ses}_T1w.json", admin, 10)
    sub2 = _folder(root, "sub-02", admin)
    _item(_folder(sub2, "anat", admin), "sub-02_T1w.nii", admin, 100)
    func = _folder(sub2, "func", admin)
    _item(func, "sub-02_task-rest_bold.nii.gz", admin, 1000)
    _item(func, "converted", admin, 5, nifti={})
    for skipped in ("derivatives", "sourcedata", "code", ".hidden"):
        _item(_folder(_folder(root, skipped, admin), "anat", admin), "x.nii.gz", admin, 7777)
    _item(_folder(sub2, "derivatives", admin), "y.nii.gz", admin, 7777)
    # fuori da sub-*: non contano, come nella matrice
    _item(_folder(_folder(root, "phenotype", admin), "anat", admin), "z.nii.gz", admin, 7777)
    return {"root": root, "sub1": sub1}


def test_counts_and_size(server, people, study):
    (doc,) = _get(server, people["colleague"]).json
    assert doc["name"] == "study" and doc["bids"] and "access" not in doc and "diadema" not in doc
    assert doc["summary"] == {"subjects": 2, "sessions": 2, "datatypes": {"anat": 3, "func": 2},
                              "sizeBytes": 1 + 2 * 110 + 100 + 1000 + 5, "validation": None}


def test_private_subfolder_is_excluded_and_stranger_sees_nothing(server, people, study):
    Folder().setAccessList(study["sub1"], {"users": [{"id": people["admin"]["_id"], "level": AccessType.ADMIN}],
                                           "groups": []}, save=True)
    (doc,) = _get(server, people["colleague"]).json
    assert doc["summary"] == {"subjects": 1, "sessions": 0, "datatypes": {"anat": 1, "func": 2},
                              "sizeBytes": 1 + 100 + 1000 + 5, "validation": None}
    assert _get(server, people["admin"]).json[0]["summary"]["subjects"] == 2
    assert _get(server, people["stranger"]).json == []
    assert _get(server, None).json == []


@pytest.mark.parametrize("state, expected", [
    ({"status": "completed", "results": {"errors": 2, "warnings": 3, "timestamp": "2026-12-27T10:00:00Z",
                                         "issues": [{"location": "/sub-01"}]}},
     {"status": "completed", "errors": 2, "warnings": 3, "date": "2026-12-27T10:00:00Z"}),
    # rilancio: i risultati precedenti restano sulla cartella ma non sono quelli del job in corso
    ({"status": "queued", "results": {"errors": 2, "warnings": 3, "timestamp": "t"}},
     {"status": "queued", "errors": None, "warnings": None, "date": None}),
    ({"status": "error", "error": {"message": "m", "timestamp": "2026-12-27T11:00:00Z"}},
     {"status": "error", "errors": None, "warnings": None, "date": "2026-12-27T11:00:00Z"}),
])
def test_validation(server, people, study, state, expected):
    Folder().update({"_id": study["root"]["_id"]}, {"$set": {"diadema.bids-validator": state}})
    assert _get(server, people["colleague"]).json[0]["summary"]["validation"] == expected


def test_derivative_has_only_participants_count(server, people):
    for name, extra in (("with", {"participants": {"count": 12, "columns": []}}), ("without", {})):
        root = _dataset(people["collection"], name, people["admin"], isDerivative=True, **extra)
        _folder(root, "sub-01", people["admin"])
    got = {d["name"]: d["summary"] for d in _get(server, people["admin"]).json}
    empty = {"sessions": None, "datatypes": None, "sizeBytes": None, "validation": None}
    assert got == {"with": {"subjects": 12, **empty}, "without": {"subjects": None, **empty}}


def test_summary_can_be_disabled_and_paging_is_unchanged(server, people, study):
    _dataset(people["collection"], "zz", people["admin"])
    plain = _get(server, people["admin"], summary="false", limit=1)
    full = _get(server, people["admin"], limit=1)
    assert "summary" not in plain.json[0]
    assert {k: v for k, v in full.json[0].items() if k != "summary"} == plain.json[0]
    assert full.headers.get("Girder-Total-Count") == plain.headers.get("Girder-Total-Count") == 2


def test_fifty_datasets_of_twenty_units(server, people):
    admin = people["admin"]
    for d in range(50):
        root = _dataset(people["collection"], f"ds{d:02d}", admin)
        for s in range(20):
            anat = _folder(_folder(root, f"sub-{s:02d}", admin), "anat", admin)
            _item(anat, f"sub-{s:02d}_T1w.nii.gz", admin, 100)
    times = {}
    for flag in ("false", "true"):
        start = time.perf_counter()
        docs = _get(server, people["colleague"], limit=0, summary=flag).json
        times[flag] = time.perf_counter() - start
    assert len(docs) == 50
    assert all(d["summary"] == {"subjects": 20, "sessions": 0, "datatypes": {"anat": 20}, "sizeBytes": 2000,
                                "validation": None} for d in docs)
    print(f"\n50x20: without summary {times['false']:.3f}s, with summary {times['true']:.3f}s")
    assert times["true"] < 10
