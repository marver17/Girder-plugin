import gzip
import io
import json
import os
import struct

import pytest
from girder import events
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.upload import Upload

from girder_bids_import.check import check_paths, gzip_intact

pytestmark = pytest.mark.plugin("bids_import")

DESCRIPTION = {"Name": "synthetic", "BIDSVersion": "1.9.0"}
VALID = [
    "dataset_description.json", "participants.tsv", "README",
    "sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz", "sub-01/ses-01/anat/sub-01_ses-01_T1w.json",
    "sub-01/ses-01/func/sub-01_ses-01_task-rest_run-1_bold.nii.gz", "sub-01/ses-01/sub-01_ses-01_scans.tsv",
    "sub-02/anat/sub-02_T1w.nii.gz", "derivatives/anything/goes.txt",
]


# --- controllo dei nomi, senza Girder ---

def test_check_valid_dataset_has_no_warnings():
    report = check_paths(VALID, DESCRIPTION)
    assert report == {"warnings": [], "subjects": 2, "sessions": 1, "files": len(VALID)}


@pytest.mark.parametrize("path, code", [
    ("notes.docx", "UNEXPECTED_TOP_LEVEL_FILE"),
    ("subject01/anat/x.nii.gz", "UNEXPECTED_TOP_LEVEL_FOLDER"),
    ("sub-01/ses-0_1/anat/sub-01_ses-0_1_T1w.nii.gz", "INVALID_SESSION_FOLDER"),
    ("sub-01/scans/sub-01_T1w.nii.gz", "INVALID_DATATYPE_FOLDER"),
    ("sub-01/anat/extra/sub-01_T1w.nii.gz", "INVALID_DATATYPE_FOLDER"),
    ("sub-01/anat/T1w.nii.gz", "INVALID_FILENAME"),
    ("sub-01/anat/sub-02_T1w.nii.gz", "NAME_DOES_NOT_MATCH_FOLDERS"),
    ("sub-01/ses-01/anat/sub-01_T1w.nii.gz", "NAME_DOES_NOT_MATCH_FOLDERS"),
    ("sub-01/notes.txt", "UNEXPECTED_FILE"),
    ("sub-01/ses-01/sub-01_ses-01_sessions.tsv", "UNEXPECTED_FILE"),
    ("sub-01/anat/sub-01_ses-01_T1w.nii.gz", "NAME_DOES_NOT_MATCH_FOLDERS"),
])
def test_check_reports_each_problem(path, code):
    (warning,) = check_paths(["dataset_description.json", path], DESCRIPTION)["warnings"]
    assert warning["code"] == code


@pytest.mark.parametrize("description, code", [(None, "MISSING_DATASET_DESCRIPTION"),
                                               (False, "INVALID_DATASET_DESCRIPTION"),
                                               ({"Name": "x"}, "INVALID_DATASET_DESCRIPTION")])
def test_check_dataset_description(description, code):
    assert check_paths([], description)["warnings"][0]["code"] == code


# --- integrita' dei .nii.gz ---

def _nifti(members=1):
    head = bytearray(352)
    struct.pack_into("<i", head, 0, 348)
    struct.pack_into("<8h", head, 40, 3, 16, 16, 16, 1, 1, 1, 1)
    struct.pack_into("<h", head, 72, 16)
    struct.pack_into("<f", head, 108, 352)
    head[344:348] = b"n+1\0"
    data = bytes(head) + bytes(range(256)) * 32  # 16*16*16 voxel a 16 bit
    step = -(-len(data) // members)
    return b"".join(gzip.compress(data[i:i + step]) for i in range(0, len(data), step))


@pytest.mark.parametrize("data, intact", [
    (_nifti(), True),
    (_nifti(members=3), True),  # ISIZE e' solo dell'ultimo membro: si decide decomprimendo
    (_nifti()[:len(_nifti()) // 2], False),
    (_nifti()[:-3], False),
    (gzip.compress(b"not a nifti"), True),  # gzip integro, header sconosciuto
    (b"\x00" * 8, False),
])
def test_gzip_intact(data, intact):
    assert gzip_intact(io.BytesIO(data)) is intact


def test_check_warns_on_truncated_nifti(server, people):
    staging = _staged(server, people)
    _put(staging, people["uploader"], "sub-01/ses-01/anat/sub-01_ses-01_T2w.nii.gz", _nifti()[:100])
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/check", user=people["uploader"])
    assert resp.json["warnings"] == [{"code": "CORRUPT_GZIP", "path": "sub-01/ses-01/anat/sub-01_ses-01_T2w.nii.gz"}]


def test_check_skips_links_and_warns_on_unreadable_files(server, people):
    staging = _staged(server, people, ["dataset_description.json"])
    item = Item().createItem("sub-01_T1w.nii.gz", people["uploader"], staging)
    File().createLinkFile("sub-01_T1w.nii.gz", item, "item", "http://example.invalid/x", people["uploader"])
    lost = _put(staging, people["uploader"], "sub-01/anat/sub-01_T2w.nii.gz", _nifti())
    os.remove(File().getLocalFilePath(lost))
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/check", user=people["uploader"])
    assert resp.status == "200 OK", resp.json
    assert [w for w in resp.json["warnings"] if w["code"].startswith(("CORRUPT", "UNREADABLE"))] == [
        {"code": "UNREADABLE_FILE", "path": "sub-01/anat/sub-01_T2w.nii.gz"}]


# --- route ---

def _create(server, user, coll, name="ds-001"):
    return server.request(path="/bids_import/staging", method="POST", user=user, params={
        "name": name, "destinationType": "collection", "destinationId": str(coll["_id"])})


def _put(folder_path_root, user, relpath, data):
    folder = folder_path_root
    *dirs, name = relpath.split("/")
    for d in dirs:
        folder = Folder().createFolder(folder, d, parentType="folder", creator=user, reuseExisting=True)
    return Upload().uploadFromFile(io.BytesIO(data), len(data), name, parentType="folder", parent=folder, user=user)


def _staged(server, people, files=None):
    resp = _create(server, people["uploader"], people["collection"])
    assert resp.status == "200 OK", resp.json
    staging = Folder().load(resp.json["_id"], force=True)
    for rel in files or ["dataset_description.json", "sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz",
                         "sub-01/ses-01/anat/sub-01_ses-01_T1w.json"]:
        body = (json.dumps(DESCRIPTION).encode() if rel == "dataset_description.json"
                else _nifti() if rel.endswith(".nii.gz") else b"\x00" * 8)
        _put(staging, people["uploader"], rel, body)
    return staging


def test_create_requires_login_and_write_on_destination(server, people):
    assert _create(server, None, people["collection"]).status == "401 Unauthorized"
    assert _create(server, people["colleague"], people["collection"]).status == "403 Forbidden"  # solo READ
    assert _create(server, people["uploader"], people["collection"], name="../x").status == "400 Bad Request"


def test_staging_is_private_to_the_uploader(server, people):
    staging = _staged(server, people)
    root = Folder().load(staging["parentId"], force=True)
    assert root["name"] == "BIDS staging" and root["parentCollection"] == "user"
    for other in ("colleague", "stranger"):
        resp = server.request(path=f"/folder/{staging['_id']}", user=people[other])
        assert resp.status == "403 Forbidden"
        resp = server.request(path=f"/bids_import/staging/{staging['_id']}/check", user=people[other])
        assert resp.status == "403 Forbidden"


def test_check_route_reports_names(server, people):
    staging = _staged(server, people, ["sub-01/anat/T1w.nii.gz"])
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/check", user=people["uploader"])
    assert resp.status == "200 OK"
    assert [w["code"] for w in resp.json["warnings"]] == ["MISSING_DATASET_DESCRIPTION", "INVALID_FILENAME"]


def test_promote_groups_sidecars_moves_and_takes_destination_access(server, people):
    staging = _staged(server, people)
    ingested = []
    events.bind("data.process", "test_bids_import", lambda e: ingested.append(e.info["file"]["name"]))
    try:
        resp = server.request(path=f"/bids_import/staging/{staging['_id']}/promote", method="POST",
                              user=people["uploader"])
    finally:
        events.unbind("data.process", "test_bids_import")
    assert resp.status == "200 OK", resp.json
    assert resp.json["warnings"] == []

    ds = Folder().load(staging["_id"], force=True)
    assert (ds["parentId"], ds["parentCollection"], ds["name"]) == (people["collection"]["_id"], "collection", "ds-001")
    anat = Folder().findOne({"name": "anat", "baseParentId": people["collection"]["_id"]})
    (item,) = list(Folder().childItems(anat))  # il sidecar e' entrato nell'item del NIfTI
    assert sorted(f["name"] for f in Item().childFiles(item)) == [
        "sub-01_ses-01_T1w.json", "sub-01_ses-01_T1w.nii.gz"]
    assert ingested == ["sub-01_ses-01_T1w.nii.gz"]

    # permessi della destinazione su tutto il sottoalbero: il collega (READ) legge, l'estraneo no
    assert server.request(path=f"/folder/{anat['_id']}", user=people["colleague"]).status == "200 OK"
    assert server.request(path=f"/item/{item['_id']}", user=people["stranger"]).status == "403 Forbidden"
    # una seconda promozione e' rifiutata
    again = server.request(path=f"/bids_import/staging/{staging['_id']}/promote", method="POST",
                           user=people["admin"])
    assert again.status == "409 Conflict"


def test_promote_returns_warnings_but_does_not_block(server, people):
    staging = _staged(server, people, ["sub-01/anat/T1w.nii.gz"])
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/promote", method="POST",
                          user=people["uploader"])
    assert resp.status == "200 OK"
    assert len(resp.json["warnings"]) == 2
    assert Folder().load(staging["_id"], force=True)["parentCollection"] == "collection"


def test_promote_rechecks_write_and_name_at_destination(server, people):
    from girder.models.collection import Collection

    staging = _staged(server, people)
    Folder().createFolder(people["collection"], "ds-001", parentType="collection", creator=people["admin"])
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/promote", method="POST",
                          user=people["uploader"])
    assert resp.status == "409 Conflict"

    Folder().remove(Folder().findOne({"name": "ds-001", "parentId": people["collection"]["_id"]}))
    coll = Collection().setUserAccess(people["collection"], people["uploader"], None, save=True)
    assert coll
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/promote", method="POST",
                          user=people["uploader"])
    assert resp.status == "403 Forbidden"
    assert Folder().load(staging["_id"], force=True)["parentCollection"] == "folder"  # resta in staging


def test_promote_refuses_plain_folders(server, people, admin):
    plain = Folder().createFolder(people["uploader"], "plain", parentType="user", creator=people["uploader"])
    resp = server.request(path=f"/bids_import/staging/{plain['_id']}/promote", method="POST",
                          user=people["uploader"])
    assert resp.status == "400 Bad Request"


def _promote(server, user, staging):
    return server.request(path=f"/bids_import/staging/{staging['_id']}/promote", method="POST", user=user)


def test_responses_do_not_expose_access_lists(server, people):
    resp = _create(server, people["uploader"], people["collection"])
    assert resp.status == "200 OK" and "access" not in resp.json
    staging = Folder().load(resp.json["_id"], force=True)
    resp = _promote(server, people["uploader"], staging)
    assert resp.status == "200 OK" and "access" not in resp.json["folder"]


def test_sizes_stay_consistent_after_grouping(server, people):
    from girder.models.collection import Collection
    from girder.models.file import File

    staging = _staged(server, people)
    assert _promote(server, people["uploader"], staging).status == "200 OK"
    ds = Folder().load(staging["_id"], force=True)
    total = sum(f["size"] for f in File().find({"itemId": {"$in": [i["_id"] for i in Item().find(
        {"baseParentId": people["collection"]["_id"]})]}}))
    assert Collection().load(people["collection"]["_id"], force=True)["size"] == total
    assert Folder().getSizeRecursive(ds) == total


def test_promote_refuses_subfolders_the_user_cannot_administer(server, people):
    from girder.constants import AccessType

    staging = _staged(server, people)
    foreign = Folder().createFolder(staging, "sub-99", parentType="folder", creator=people["admin"])
    Folder().setAccessList(foreign, {"users": [{"id": people["admin"]["_id"], "level": AccessType.ADMIN,
                                                "flags": []},
                                               {"id": people["uploader"]["_id"], "level": AccessType.WRITE,
                                                "flags": []}], "groups": []}, save=True)
    resp = _promote(server, people["uploader"], staging)
    assert resp.status == "403 Forbidden"
    assert Folder().load(staging["_id"], force=True)["parentCollection"] == "folder"


def test_promote_into_a_folder_and_by_a_site_admin(server, people):
    from girder.constants import AccessType

    project = Folder().createFolder(people["collection"], "project", parentType="collection",
                                    creator=people["admin"])
    resp = server.request(path="/bids_import/staging", method="POST", user=people["uploader"], params={
        "name": "ds-002", "destinationType": "folder", "destinationId": str(project["_id"])})
    assert resp.status == "200 OK", resp.json
    staging = Folder().load(resp.json["_id"], force=True)
    assert _promote(server, people["admin"], staging).status == "200 OK"  # admin del sito: ADMIN ovunque
    ds = Folder().load(staging["_id"], force=True)
    assert (ds["parentId"], ds["parentCollection"]) == (project["_id"], "folder")
    assert Folder().hasAccess(ds, people["colleague"], AccessType.READ)


def test_item_with_the_same_name_blocks_a_folder_destination(server, people):
    project = Folder().createFolder(people["collection"], "p2", parentType="collection", creator=people["admin"])
    Item().createItem("ds-003", people["admin"], project)
    resp = server.request(path="/bids_import/staging", method="POST", user=people["uploader"], params={
        "name": "ds-003", "destinationType": "folder", "destinationId": str(project["_id"])})
    assert resp.status == "409 Conflict"


def test_link_file_as_dataset_description_is_a_warning(server, people):
    from girder.models.file import File

    staging = _staged(server, people, ["sub-01/anat/sub-01_T1w.nii.gz"])
    item = Item().createItem("dataset_description.json", people["uploader"], staging)
    File().createLinkFile("dataset_description.json", item, "item", "http://example.org/x", people["uploader"])
    resp = server.request(path=f"/bids_import/staging/{staging['_id']}/check", user=people["uploader"])
    assert resp.status == "200 OK"
    assert resp.json["warnings"][0]["code"] == "INVALID_DATASET_DESCRIPTION"


def test_interrupted_promotion_can_be_retried(server, people, monkeypatch):
    import girder_bids_import.rest as rest

    staging = _staged(server, people)
    real = rest._apply_access
    monkeypatch.setattr(rest, "_apply_access", lambda *a: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(AssertionError, match="crash"):  # pytest-girder trasforma il 500 in AssertionError
        _promote(server, people["uploader"], staging)
    monkeypatch.setattr(rest, "_apply_access", real)
    assert Folder().load(staging["_id"], force=True)["parentCollection"] == "collection"  # gia' spostata
    assert _promote(server, people["uploader"], staging).status == "200 OK"


def test_staging_does_not_inherit_a_shared_staging_root(server, people):
    from girder.constants import AccessType

    first = _staged(server, people)
    root = Folder().load(first["parentId"], force=True)
    Folder().setUserAccess(root, people["stranger"], AccessType.READ, save=True)
    resp = _create(server, people["uploader"], people["collection"], name="ds-010")
    assert server.request(path=f"/folder/{resp.json['_id']}", user=people["stranger"]).status == "403 Forbidden"


# --- revisione di sicurezza: indice che fallisce e promozioni concorrenti ---

def test_promote_survives_a_failing_index_and_still_ingests(server, people, monkeypatch):
    import girder_bids_import.dataset as dataset

    staging = _staged(server, people)
    _put(staging, people["uploader"], "participants.tsv",
         b"participant_id\tnote\nsub-01\t" + b"x" * 200_000 + b"\n")

    def boom(*a, **k):
        raise OverflowError("hostile")

    monkeypatch.setattr(dataset, "summarize", boom)
    ingested = []
    events.bind("data.process", "test_bids_import", lambda e: ingested.append(e.info["file"]["name"]))
    try:
        resp = _promote(server, people["uploader"], staging)
    finally:
        events.unbind("data.process", "test_bids_import")
    assert resp.status == "200 OK", resp.json
    assert ingested == ["sub-01_ses-01_T1w.nii.gz"]


def test_promotion_already_running_is_refused(server, people):
    import datetime

    staging = _staged(server, people)
    Folder().update({"_id": staging["_id"]}, {"$set": {"bidsImport.promoting": datetime.datetime.now(datetime.timezone.utc)}})
    assert _promote(server, people["uploader"], staging).status == "409 Conflict"
    assert Folder().load(staging["_id"], force=True)["parentId"] == staging["parentId"]  # non spostato


def test_failed_promotion_releases_the_claim(server, people, monkeypatch):
    import girder_bids_import.rest as rest

    staging = _staged(server, people)

    def boom(folder):
        raise OSError("disco")

    monkeypatch.setattr(rest, "_group_sidecars", boom)
    with pytest.raises(AssertionError, match="disco"):  # pytest-girder trasforma il 500 in AssertionError
        _promote(server, people["uploader"], staging)
    assert "promoting" not in Folder().load(staging["_id"], force=True)["bidsImport"]
    monkeypatch.undo()
    resp = _promote(server, people["uploader"], staging)
    assert resp.status == "200 OK", resp.json
    assert "promoting" not in resp.json["folder"]["bidsImport"]


def test_stale_promotion_claim_is_taken_over(server, people):
    import datetime

    staging = _staged(server, people)
    old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=31)
    Folder().update({"_id": staging["_id"]}, {"$set": {"bidsImport.promoting": old}})
    resp = _promote(server, people["uploader"], staging)
    assert resp.status == "200 OK", resp.json
    assert "promoting" not in Folder().load(staging["_id"], force=True)["bidsImport"]


def test_failed_promotion_does_not_release_a_claim_taken_over(server, people, monkeypatch):
    import datetime
    from girder_bids_import import rest

    staging = _staged(server, people)
    newer = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)

    def boom(self, folder, *args):
        # un'altra richiesta subentra (claim piu' recente) mentre questa fallisce
        Folder().update({"_id": folder["_id"]}, {"$set": {"bidsImport.promoting": newer}})
        raise RuntimeError("boom")

    monkeypatch.setattr(rest.BidsImportResource, "_promote", boom)
    with pytest.raises(AssertionError, match="boom"):  # pytest-girder trasforma il 500 in AssertionError
        _promote(server, people["uploader"], staging)
    stored = Folder().load(staging["_id"], force=True)["bidsImport"]["promoting"]
    assert abs((stored.replace(tzinfo=datetime.timezone.utc) - newer).total_seconds()) < 1


def test_deeply_nested_description_does_not_break_promotion(server, people):
    staging = _staged(server, people, ["sub-01/anat/sub-01_T1w.nii.gz"])
    _put(staging, people["uploader"], "dataset_description.json", b"[" * 100_000 + b"]" * 100_000)
    resp = _promote(server, people["uploader"], staging)
    assert resp.status == "200 OK", resp.json
    assert [w["code"] for w in resp.json["warnings"]] == ["INVALID_DATASET_DESCRIPTION"]
