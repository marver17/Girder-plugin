import io
import json

import pytest
from girder.constants import AccessType
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.upload import Upload

from girder_bids_import.description import MAX_LIST, MAX_TEXT, sanitize

pytestmark = pytest.mark.plugin("bids_import")


# --- filtro della descrizione, senza Girder ---

def test_sanitize_keeps_only_known_fields_and_types():
    out = sanitize({
        "Name": "<img src=x onerror=alert(1)>", "BIDSVersion": "1.9.0", "License": 3,
        "Authors": ["A", 7, "", "B"], "PatientName": "X", "Funding": "single string",
        "GeneratedBy": [{"Name": "MRIQC", "Version": "25.1", "Container": {"Type": "docker", "Secret": "s"}},
                        "junk", {"Version": "no name is still kept"}],
        "SourceDatasets": [{"DOI": "10.1/x", "Extra": 1}, 5],
    })
    d = out["description"]
    assert d["Name"] == "<img src=x onerror=alert(1)>"  # testo: l'escape e' del client
    assert "License" not in d and "PatientName" not in d
    assert d["Authors"] == ["A", "B"] and d["Funding"] == ["single string"]
    assert d["GeneratedBy"] == [{"Name": "MRIQC", "Version": "25.1", "Container": {"Type": "docker"}},
                                {"Version": "no name is still kept"}]
    assert d["SourceDatasets"] == [{"DOI": "10.1/x"}]
    assert d["DatasetType"] == "raw"  # BIDS: assente vale raw
    assert out == {**out, "valid": True, "isDerivative": False, "droppedKeys": 1}


def test_sanitize_limits_text_and_lists():
    d = sanitize({"Name": "x" * (MAX_TEXT + 10), "Authors": [f"a{i}" for i in range(MAX_LIST + 10)]})["description"]
    assert len(d["Name"]) == MAX_TEXT and len(d["Authors"]) == MAX_LIST


@pytest.mark.parametrize("raw", [None, [], "x", {"Name": "only name"}])
def test_sanitize_marks_incomplete_descriptions_invalid(raw):
    assert sanitize(raw)["valid"] is False


# --- indice su Mongo e route ---

def _upload_json(folder, user, obj, name="dataset_description.json"):
    data = json.dumps(obj).encode()
    return Upload().uploadFromFile(io.BytesIO(data), len(data), name, parentType="folder", parent=folder, user=user)


@pytest.fixture
def datasets(people):
    """Un raw e un suo derivato MRIQC nella collection; un dataset privato dell'estraneo."""
    admin, coll = people["admin"], people["collection"]
    raw = Folder().createFolder(coll, "study-raw", parentType="collection", creator=admin)
    _upload_json(raw, admin, {"Name": "Study Raw", "BIDSVersion": "1.9.0", "Authors": ["A"]})
    der = Folder().createFolder(Folder().createFolder(raw, "derivatives", creator=admin), "mriqc", creator=admin)
    _upload_json(der, admin, {"Name": "QC", "BIDSVersion": "1.9.0", "DatasetType": "derivative",
                              "GeneratedBy": [{"Name": "MRIQC", "Version": "25.1"}]})
    mine = Folder().createFolder(people["stranger"], "mine", parentType="user", public=False,
                                 creator=people["stranger"])
    _upload_json(mine, people["stranger"], {"Name": "Private Study", "BIDSVersion": "1.8.0"})
    return {"raw": raw, "der": der, "mine": mine}


def test_upload_of_a_description_indexes_the_folder(people, datasets):
    bids = Folder().load(datasets["raw"]["_id"], force=True)["bids"]
    assert bids["description"]["Name"] == "Study Raw" and bids["valid"] and bids["readable"]
    der = Folder().load(datasets["der"]["_id"], force=True)["bids"]
    assert der["isDerivative"] and der["description"]["GeneratedBy"][0]["Name"] == "MRIQC"


def test_get_dataset_needs_read_and_is_exposed_on_the_folder(server, people, datasets):
    raw = datasets["raw"]
    resp = server.request(path=f"/bids_import/dataset/{raw['_id']}", user=people["colleague"])
    assert resp.status == "200 OK" and resp.json["present"] and resp.json["description"]["Authors"] == ["A"]
    assert server.request(path=f"/bids_import/dataset/{raw['_id']}", user=people["stranger"]).status == "403 Forbidden"
    assert server.request(path=f"/bids_import/dataset/{raw['_id']}").status == "401 Unauthorized"
    # girder_client: GET /folder/:id porta gia' il campo
    folder = server.request(path=f"/folder/{raw['_id']}", user=people["colleague"]).json
    assert folder["bids"]["description"]["Name"] == "Study Raw" and "access" not in folder


def test_find_datasets_filters_and_respects_permissions(server, people, datasets):
    def names(user, **params):
        resp = server.request(path="/bids_import/datasets", user=user, params=params)
        assert resp.status == "200 OK", resp.json
        return sorted(f["bids"]["description"]["Name"] for f in resp.json)

    assert names(people["colleague"]) == ["QC", "Study Raw"]
    assert names(people["stranger"]) == ["Private Study"]
    assert names(people["admin"], datasetType="derivative") == ["QC"]
    assert names(people["admin"], generatedBy="MRIQC") == ["QC"]
    assert names(people["admin"], name="study") == ["Private Study", "Study Raw"]
    assert names(people["admin"], name=".*") == []  # regex dell'utente escapata
    assert names(people["admin"], bidsVersion="1.8.0") == ["Private Study"]


def test_index_route_refreshes_and_removes(server, people, datasets):
    raw = datasets["raw"]
    assert server.request(path=f"/bids_import/dataset/{raw['_id']}/index", method="POST",
                          user=people["colleague"]).status == "403 Forbidden"  # solo READ
    Item().remove(Item().findOne({"folderId": raw["_id"], "name": "dataset_description.json"}))
    resp = server.request(path=f"/bids_import/dataset/{raw['_id']}/index", method="POST", user=people["admin"])
    assert resp.status == "200 OK" and resp.json["present"] is False
    assert "bids" not in Folder().load(raw["_id"], force=True)


def test_unreadable_description_is_indexed_as_unreadable(server, people):
    from girder.models.file import File

    folder = Folder().createFolder(people["collection"], "linked", parentType="collection", creator=people["admin"])
    item = Item().createItem("dataset_description.json", people["admin"], folder)
    File().createLinkFile("dataset_description.json", item, "item", "http://example.org/x", people["admin"])
    resp = server.request(path=f"/bids_import/dataset/{folder['_id']}/index", method="POST", user=people["admin"])
    assert resp.json["present"] and resp.json["readable"] is False and resp.json["valid"] is False


def test_promotion_indexes_the_dataset_with_counts(server, people):
    from .test_bids_import import _promote, _staged

    staging = _staged(server, people)
    assert _promote(server, people["uploader"], staging).status == "200 OK"
    ds = Folder().load(staging["_id"], force=True)
    assert ds["bids"]["description"]["Name"] == "synthetic"
    assert (ds["bidsImport"]["subjects"], ds["bidsImport"]["sessions"], ds["bidsImport"]["files"]) == (1, 1, 3)
    assert Folder().hasAccess(ds, people["colleague"], AccessType.READ)


def _desc_item(folder):
    return Item().findOne({"folderId": folder["_id"], "name": "dataset_description.json"})


def test_index_follows_deletion_through_rest(server, people, datasets):
    raw, der = datasets["raw"], datasets["der"]
    resp = server.request(path=f"/item/{_desc_item(raw)['_id']}", method="DELETE", user=people["admin"])
    assert resp.status == "200 OK"
    assert "bids" not in Folder().load(raw["_id"], force=True)  # il testo non sopravvive al file
    file = next(Item().childFiles(_desc_item(der)))
    assert server.request(path=f"/file/{file['_id']}", method="DELETE", user=people["admin"]).status == "200 OK"
    bids = Folder().load(der["_id"], force=True)["bids"]
    assert bids["readable"] is False and bids["description"] == {"DatasetType": "raw"}


def test_index_follows_rename_and_move(server, people, datasets):
    raw, admin = datasets["raw"], people["admin"]
    item = _desc_item(raw)
    resp = server.request(path=f"/item/{item['_id']}", method="PUT", user=admin, params={"name": "old.json"})
    assert resp.status == "200 OK" and "bids" not in Folder().load(raw["_id"], force=True)
    server.request(path=f"/item/{item['_id']}", method="PUT", user=admin,
                   params={"name": "dataset_description.json"})
    assert Folder().load(raw["_id"], force=True)["bids"]["description"]["Name"] == "Study Raw"

    other = Folder().createFolder(people["collection"], "other", parentType="collection", creator=admin)
    resp = server.request(path=f"/item/{item['_id']}", method="PUT", user=admin, params={"folderId": str(other["_id"])})
    assert resp.status == "200 OK"
    assert "bids" not in Folder().load(raw["_id"], force=True)
    assert Folder().load(other["_id"], force=True)["bids"]["description"]["Name"] == "Study Raw"


def test_search_hides_unpromoted_staging_unless_asked(server, people):
    from .test_bids_import import _staged

    _staged(server, people)  # il dataset_description.json caricato nello staging lo indicizza
    names = lambda **p: sorted(f["name"] for f in server.request(  # noqa: E731
        path="/bids_import/datasets", user=people["uploader"], params=p).json)
    assert names() == [] and names(includeStaging="true") == ["ds-001"]


def test_anonymous_sees_public_datasets_only(server, people, datasets):
    # ricaricata: il documento della fixture e' di prima dell'indice e il save lo riscriverebbe (limite noto)
    Folder().setPublic(Folder().load(datasets["raw"]["_id"], force=True), True, save=True)
    resp = server.request(path="/bids_import/datasets")
    assert resp.status == "200 OK" and [f["name"] for f in resp.json] == ["study-raw"]
    assert server.request(path=f"/bids_import/dataset/{datasets['raw']['_id']}").status == "200 OK"


# --- D5: participants.tsv, solo aggregati ---

PARTICIPANTS = "participant_id\tage\tsex\n" + "".join(
    f"sub-{i:02d}\t{30 + i}\t{'F' if i % 2 else 'M'}\n" for i in range(1, 13))


def _upload_text(folder, user, name, text):
    data = text.encode()
    return Upload().uploadFromFile(io.BytesIO(data), len(data), name, parentType="folder", parent=folder, user=user)


def test_participants_are_indexed_as_aggregates_only(server, people, datasets):
    raw, admin = datasets["raw"], people["admin"]
    _upload_text(raw, admin, "participants.tsv", PARTICIPANTS)
    _upload_json(raw, admin, {"sex": {"Levels": {"F": "female", "M": "male"}}}, name="participants.json")

    folder = server.request(path=f"/folder/{raw['_id']}", user=people["colleague"]).json
    part = folder["bids"]["participants"]
    assert part["count"] == 12
    sex = next(c for c in part["columns"] if c["name"] == "sex")
    assert sex["counts"] == {"F": 6, "M": 6} and sex["labels"] == {"F": "female", "M": "male"}
    assert "sub-01" not in json.dumps(folder)  # nessuna riga, nessun ID su Mongo e nelle risposte

    def names(**params):
        return [f["name"] for f in server.request(path="/bids_import/datasets", user=admin, params=params).json]

    assert names(minParticipants=10) == ["study-raw"] and names(minParticipants=13) == []
    assert names(hasColumn="sex") == ["study-raw"] and names(hasColumn="diagnosis") == []

    Item().remove(Item().findOne({"folderId": raw["_id"], "name": "participants.tsv"}))
    bids = Folder().load(raw["_id"], force=True)["bids"]
    assert "participants" not in bids and bids["description"]["Name"] == "Study Raw"


def test_participants_uploaded_before_the_description_are_picked_up(people):
    admin = people["admin"]
    folder = Folder().createFolder(people["collection"], "late", parentType="collection", creator=admin)
    _upload_text(folder, admin, "participants.tsv", PARTICIPANTS)
    assert "bids" not in Folder().load(folder["_id"], force=True)  # senza descrizione non e' un dataset
    _upload_json(folder, admin, {"Name": "Late", "BIDSVersion": "1.9.0"})
    assert Folder().load(folder["_id"], force=True)["bids"]["participants"]["count"] == 12


def test_empty_description_is_unreadable(people):
    admin = people["admin"]
    folder = Folder().createFolder(people["collection"], "empty", parentType="collection", creator=admin)
    Upload().uploadFromFile(io.BytesIO(b""), 0, "dataset_description.json", parentType="folder",
                            parent=folder, user=admin)
    assert Folder().load(folder["_id"], force=True)["bids"]["readable"] is False
