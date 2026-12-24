"""Ricerca coorte, export e coorti salvate (F3 ridotta). Solo dati sintetici."""

import io

import pytest
from girder.constants import AccessType
from girder.models.collection import Collection
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.upload import Upload
from pytest_girder.assertions import assertStatus, assertStatusOk
from pytest_girder.utils import getResponseBody

pytestmark = pytest.mark.plugin("bids_hive")

# colonne identificative inventate: non devono mai uscire
PARTICIPANTS = (
    "participant_id\tage\tsex\tgroup\tname\tbirth_date\tPatientID\n"
    "sub-01\t34\tF\tpatient\tMARKNAME\t1990-01-01\tMARKPID\n"
    "sub-02\t93\tM\t=cmd()\tMARKNAME\t1931-01-01\tMARKPID\n"
)
SECRETS = ("MARK", "1990-01-01", "1931-01-01", "birth_date", "PatientID", "=cmd")


def _folder(parent, name, owner, parent_type="folder"):
    return Folder().createFolder(parent, name, parentType=parent_type, creator=owner, reuseExisting=True,
                                 public=False)


def _dataset(owner, name="DS"):
    root = _folder(owner, name, owner, "user")
    Item().createItem("dataset_description.json", owner, root)
    for name_, data in (("participants.tsv", PARTICIPANTS),):
        Upload().uploadFromFile(io.BytesIO(data.encode()), len(data), name_, parentType="folder",
                                parent=root, user=owner)
    sessions, items = {}, {}
    for sub in ("sub-01", "sub-02"):
        ses = _folder(_folder(root, sub, owner), "ses-01", owner)
        anat = _folder(ses, "anat", owner)
        sessions[sub] = ses
        for suffix in ("T1w", "FLAIR"):
            items[sub, suffix] = Item().createItem(f"{sub}_ses-01_{suffix}.nii.gz", owner, anat)
    # le maschere nei derivati non sono immagini della coorte
    deriv = _folder(_folder(root, "derivatives", owner), "lstai", owner)
    Item().createItem("dataset_description.json", owner, deriv)
    Item().createItem("sub-01_ses-01_mask.nii.gz", owner, _folder(_folder(deriv, "sub-01", owner), "anat", owner))

    Item().update({"_id": items["sub-01", "T1w"]["_id"]},
                  {"$set": {"diadema.mriqc.results.metrics": {"cjv": 0.3, "snr_total": 12.0, "x_name": "MARK"}}})
    Item().update({"_id": items["sub-02", "T1w"]["_id"]},
                  {"$set": {"diadema.mriqc.results.metrics": {"cjv": 0.8}}})
    Folder().update({"_id": sessions["sub-01"]["_id"]}, {"$set": {
        "diadema.mriqc.status": "completed",
        "diadema.lstai": {"status": "completed", "results": {"lesion_count": 4, "total_volume_ml": 2.5}}}})
    return root, sessions, items


def _get(server, user, path="/bids_hive/cohort", **params):
    resp = server.request(path=path, user=user, params=params)
    assertStatusOk(resp)
    return resp.json


def _export(server, user, **params):
    resp = server.request(path="/bids_hive/cohort/export", user=user, params=params, isJson=False)
    assertStatusOk(resp)
    return getResponseBody(resp)


def test_rows_filters_sort_paging(server, admin, fsAssetstore):
    root, sessions, items = _dataset(admin)
    out = _get(server, admin)
    assert (out["total"], out["sessions"]) == (4, 2)
    row = next(r for r in out["rows"] if r["itemId"] == str(items["sub-01", "T1w"]["_id"]))
    assert row["sub"] == "sub-01" and row["ses"] == "ses-01"
    assert (row["datatype"], row["suffix"]) == ("anat", "T1w")
    assert row["sessionFolderId"] == str(sessions["sub-01"]["_id"])
    assert (row["status_mriqc"], row["status_freesurfer"]) == ("completed", "none")
    assert row["mriqc_cjv"] == 0.3
    assert row["lstai_research_lesion_volume_ml"] == 2.5
    assert (row["age"], row["sex"], row["group"]) == (34, "F", "patient")

    def total(**p):
        return _get(server, admin, rootId=str(root["_id"]), **p)["total"]

    assert total(sub="01") == 2
    assert total(sub="sub-02", suffix="FLAIR") == 1
    assert total(ses="01", datatype="anat") == 4
    assert total(datatype="func") == 0
    assert total(status="mriqc:completed") == 2
    assert total(status="mriqc:none,lstai:none") == 2
    assert total(sex="F", group="patient") == 2
    assert total(range="mriqc_cjv::0.5") == 1
    assert total(range="age:90:") == 2
    assert total(range="lstai_research_lesion_volume_ml:1:3,mriqc_snr_total:10:") == 1
    # radice = sessione: sub/ses presi dagli antenati
    assert _get(server, admin, rootId=str(sessions["sub-02"]["_id"]), sex="M")["total"] == 2

    page = _get(server, admin, sort="mriqc_cjv", sortdir=-1, limit=2)
    assert page["total"] == 4
    assert [r["mriqc_cjv"] for r in page["rows"]] == [0.8, 0.3]
    assert [r["mriqc_cjv"] for r in _get(server, admin, sort="mriqc_cjv", offset=1, limit=2)["rows"]] == [0.8, None]


@pytest.mark.parametrize("params", [
    {"status": "mriqc"}, {"status": "a.b:completed"}, {"range": "name:1:2"}, {"range": "age:x:"},
    {"range": "age:nan:"}, {"sort": "diadema"},
])
def test_invalid_filters(server, admin, params):
    assertStatus(server.request(path="/bids_hive/cohort", user=admin, params=params), 400)


def test_whitelist(server, admin, fsAssetstore):
    _dataset(admin)
    text = str(_get(server, admin)) + _export(server, admin) + _export(server, admin, format="tsv")
    for secret in SECRETS:
        assert secret not in text, secret
    assert {r["age"] for r in _get(server, admin)["rows"]} == {34, 90}  # eta' oltre 89 raggruppata
    header = _export(server, admin, format="tsv").splitlines()[0].split("\t")
    assert "lstai_research_lesion_volume_ml" in header and "itemId" in header
    assert len(_export(server, admin, suffix="T1w").splitlines()) == 3


def test_acl(server, admin, user, fsAssetstore):
    root, sessions, _ = _dataset(admin)
    assertStatus(server.request(path="/bids_hive/cohort"), 401)
    assertStatus(server.request(path="/bids_hive/cohort/export"), 401)
    out = _get(server, user)
    assert (out["total"], out["sessions"], out["rows"]) == (0, 0, [])
    assert len(_export(server, user).splitlines()) == 1
    assertStatus(server.request(path="/bids_hive/cohort", user=user, params={"rootId": str(root["_id"])}), 403)

    # READ su tutto tranne la sessione di sub-02
    hidden = {sessions["sub-02"]["_id"]}
    hidden |= {f["_id"] for f in Folder().find({"parentId": sessions["sub-02"]["_id"]})}
    for folder in Folder().find({}):
        if folder["_id"] not in hidden:
            Folder().setUserAccess(folder, user, AccessType.READ, save=True)
    out = _get(server, user)
    assert out["total"] == 2 and {r["sub"] for r in out["rows"]} == {"sub-01"}

    # senza READ sulla radice del dataset niente participants.tsv
    Folder().setUserAccess(Folder().load(root["_id"], force=True), user, None, save=True)
    row = _get(server, user, rootId=str(sessions["sub-01"]["_id"]))["rows"][0]
    assert (row["age"], row["sex"], row["group"]) == (None, None, None)


def test_saved_cohort(server, admin, user, fsAssetstore):
    root, sessions, _ = _dataset(admin)
    resp = server.request(path="/bids_hive/cohort/saved", method="POST", user=admin,
                          params={"name": "t1", "suffix": "T1w"})
    assertStatusOk(resp)
    cid = resp.json["_id"]
    assert resp.json["count"] == 2 and "itemIds" not in resp.json
    assert [c["name"] for c in _get(server, admin, "/bids_hive/cohort/saved")] == ["t1"]

    # snapshot: i dati nuovi non entrano
    anat = Folder().findOne({"parentId": sessions["sub-01"]["_id"], "name": "anat"})
    Item().createItem("sub-01_ses-01_run-2_T1w.nii.gz", admin, anat)
    assert _get(server, admin, cohortId=cid)["total"] == 2
    assert _get(server, admin, suffix="T1w")["total"] == 3

    # la coorte e' di chi l'ha salvata
    assert _get(server, user, "/bids_hive/cohort/saved") == []
    assertStatus(server.request(path="/bids_hive/cohort", user=user, params={"cohortId": cid}), 403)
    assertStatus(server.request(path=f"/bids_hive/cohort/saved/{cid}", method="DELETE", user=user), 403)
    assertStatusOk(server.request(path=f"/bids_hive/cohort/saved/{cid}", method="DELETE", user=admin))
    assert _get(server, admin, "/bids_hive/cohort/saved") == []


@pytest.mark.parametrize("bad", ["x" * 200_000, "a\x00b"])
def test_broken_participants_tsv_does_not_break_the_search(server, admin, fsAssetstore, bad):
    root, _, _ = _dataset(admin)
    item = Item().findOne({"folderId": root["_id"], "name": "participants.tsv"})
    Item().remove(item)
    data = f"participant_id\tage\tnotes\nsub-01\t34\t{bad}\n"
    Upload().uploadFromFile(io.BytesIO(data.encode()), len(data), "participants.tsv", parentType="folder",
                            parent=root, user=admin)
    rows = _get(server, admin)["rows"]
    assert rows and all(r["age"] is None for r in rows)


def test_sex_and_handedness_only_bids_values(server, admin, fsAssetstore):
    root, _, _ = _dataset(admin)
    Item().remove(Item().findOne({"folderId": root["_id"], "name": "participants.tsv"}))
    data = "participant_id\tsex\thandedness\nsub-01\tRossiMario\tright\nsub-02\tf\tX\n"
    Upload().uploadFromFile(io.BytesIO(data.encode()), len(data), "participants.tsv", parentType="folder",
                            parent=root, user=admin)
    got = {(r["sub"], r["sex"], r["handedness"]) for r in _get(server, admin)["rows"]}
    assert got == {("sub-01", None, "right"), ("sub-02", "f", None)}


def test_saved_cohort_limits_and_rechecks(server, admin, user, fsAssetstore, monkeypatch):
    from girder_bids_hive.models import cohort as model
    root, sessions, _ = _dataset(admin)
    for folder in Folder().find({}):
        Folder().setUserAccess(folder, user, AccessType.READ, save=True)
    resp = server.request(path="/bids_hive/cohort/saved", method="POST", user=user, params={"name": "u"})
    assertStatusOk(resp)
    cid = resp.json["_id"]
    assert _get(server, admin, "/bids_hive/cohort/saved") == []  # l'admin vede solo le sue

    # un item reso privato dopo il salvataggio non riappare
    hidden = Folder().findOne({"parentId": sessions["sub-02"]["_id"]})
    Folder().setUserAccess(hidden, user, None, save=True)
    assert {r["sub"] for r in _get(server, user, cohortId=cid)["rows"]} == {"sub-01"}

    for bad in ("nope", "0" * 24):
        assertStatus(server.request(path="/bids_hive/cohort", user=user, params={"cohortId": bad}), 400)
    monkeypatch.setattr(model, "MAX_SAVED", 1)
    assertStatus(server.request(path="/bids_hive/cohort/saved", method="POST", user=user, params={"name": "v"}), 400)


def test_export_accepts_the_cookie(server, admin, fsAssetstore):
    _dataset(admin)
    from girder.models.token import Token
    token = Token().createToken(admin)
    resp = server.request(path="/bids_hive/cohort/export", cookie=f"girderToken={token['_id']}", isJson=False)
    assertStatusOk(resp)
    assert getResponseBody(resp).startswith("dataset,")


def test_participant_id_path_and_entities(server, admin, fsAssetstore):
    _, sessions, items = _dataset(admin)
    func = _folder(sessions["sub-01"], "func", admin)
    bold = Item().createItem("sub-01_ses-01_task-rest_acq-mb_run-02_echo-1_bold.nii.gz", admin, func)
    odd = [Item().createItem(n, admin, func) for n in ("Mario Rossi.nii.gz", "sub-02_ses-01_bold.nii.gz")]
    rows = {r["itemId"]: r for r in _get(server, admin)["rows"]}
    row = rows[str(bold["_id"])]
    assert row["participant_id"] == "sub-01"
    assert row["path"] == "sub-01/ses-01/func/" + bold["name"]
    assert (row["run"], row["acq"], row["task"], row["echo"]) == ("02", "mb", "rest", "1")
    # nome non BIDS o di un altro soggetto: niente percorso, il testo libero non esce
    assert all(rows[str(i["_id"])]["path"] is None for i in odd)
    assert "Mario" not in str(rows) + _export(server, admin)
    assert rows[str(items["sub-01", "T1w"]["_id"])]["run"] is None
    assert _get(server, admin, task="REST", run="02", acq="mb", echo="1")["total"] == 1
    assert _get(server, admin, run="03")["total"] == 0


def test_text_filters_ignore_case_and_short_subject(server, admin, fsAssetstore):
    root, _, _ = _dataset(admin)

    def total(**p):
        return _get(server, admin, **p)["total"]

    assert total(sex="f", suffix="t1w", datatype="ANAT", group="PATIENT") == 1
    assert total(sub="SUB-01", ses="SES-01") == 2
    assert total(sub="1") == 2
    assert total(status="MRIQC:Completed") == 2
    # due etichette con lo stesso numero: non si indovina
    _folder(_folder(_folder(root, "sub-001", admin), "ses-01", admin), "anat", admin)
    anat = Folder().findOne({"parentId": Folder().findOne({"parentId": Folder().findOne(
        {"parentId": root["_id"], "name": "sub-001"})["_id"]})["_id"]})
    Item().createItem("sub-001_ses-01_T1w.nii.gz", admin, anat)
    assert total(sub="1") == 0
    assert total(sub="001") == 1
    assert total(sub="1" * 5000) == 0  # int() su migliaia di cifre: niente 500


def test_unknown_status_filter_lists_the_allowed_values(server, admin):
    for value, expected in (("nope:completed", "freesurfer"), ("mriqc:done", "completed")):
        resp = server.request(path="/bids_hive/cohort", user=admin, params={"status": value})
        assertStatus(resp, 400)
        assert expected in resp.json["message"]


def test_datasets(server, admin, user, fsAssetstore):
    assertStatus(server.request(path="/bids_hive/cohort/datasets"), 401)
    roots = [_dataset(admin, name)[0] for name in ("ds001", "Alpha")]
    coll = Collection().createCollection("Study", creator=admin, public=False)
    other = _folder(coll, "ds001", admin, "collection")
    Item().createItem("dataset_description.json", admin, other)
    out = _get(server, admin, path="/bids_hive/cohort/datasets")
    assert out["total"] == 3
    assert [(d["name"], d["parent"]) for d in out["datasets"]] == [
        ("Alpha", "admin"), ("ds001", "admin"), ("ds001", "Study")]
    page = _get(server, admin, path="/bids_hive/cohort/datasets", limit=1, offset=1)
    assert page["total"] == 3 and [d["id"] for d in page["datasets"]] == [str(roots[0]["_id"])]
    assert _get(server, user, path="/bids_hive/cohort/datasets")["datasets"] == []
    # READ sul dataset ma non su cio' che lo contiene: il nome del contenitore non esce
    Folder().setUserAccess(Folder().load(other["_id"], force=True), user, AccessType.READ, save=True)
    assert _get(server, user, path="/bids_hive/cohort/datasets")["datasets"] == [
        {"id": str(other["_id"]), "name": "ds001", "parent": None}]
