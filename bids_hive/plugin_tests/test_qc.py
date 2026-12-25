"""QC v1 (S1): regola BIDS, casi, esiti, cieca e permessi. Solo dati sintetici."""

import csv
import io
import json

import pytest
from bson import ObjectId
from girder.constants import AccessType
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.token import Token
from girder.models.upload import Upload
from girder.models.user import User
from pytest_girder.assertions import assertStatus, assertStatusOk
from pytest_girder.utils import getResponseBody

pytestmark = pytest.mark.plugin("bids_hive")

RULE = {"base": {"suffix": "T1w"},
        "overlays": [{"suffix": "T2w", "entities": {"space": "T1w"}},
                     {"suffix": "dseg", "pipeline": "lstai", "role": "labels"}]}


def _folder(parent, name, owner, parent_type="folder"):
    return Folder().createFolder(parent, name, parentType=parent_type, creator=owner, reuseExisting=True,
                                 public=False)


def _image(folder, owner, name, data=b"x"):
    item = Item().createItem(name, owner, folder)
    Upload().uploadFromFile(io.BytesIO(data), len(data), name, parentType="item", parent=item, user=owner)
    return item


@pytest.fixture
def ds(admin, fsAssetstore):
    """sub-01 completo (run-1), sub-02 senza T2w, sub-03 con due T2w ambigue."""
    root = _folder(admin, "DS", admin, "user")
    Item().createItem("dataset_description.json", admin, root)
    deriv = _folder(_folder(root, "derivatives", admin), "lstai", admin)
    items, sessions = {}, {}
    for sub in ("sub-01", "sub-02", "sub-03"):
        sessions[sub] = ses = _folder(_folder(root, sub, admin), "ses-01", admin)
        anat = _folder(ses, "anat", admin)
        stem = f"{sub}_ses-01"
        items[sub, "T1w"] = _image(anat, admin, f"{stem}_run-1_T1w.nii.gz")
        if sub == "sub-01":
            items[sub, "T2w"] = _image(anat, admin, f"{stem}_run-1_space-T1w_T2w.nii.gz")
            _image(anat, admin, f"{stem}_run-2_space-T1w_T2w.nii.gz")  # altra run: non conta
        if sub == "sub-03":
            for acq in ("a", "b"):
                _image(anat, admin, f"{stem}_acq-{acq}_space-T1w_T2w.nii.gz")
        out = _folder(_folder(_folder(deriv, sub, admin), "ses-01", admin), "anat", admin)
        items[sub, "dseg"] = _image(out, admin, f"{stem}_space-T1w_dseg.nii.gz")
    return root, sessions, items


@pytest.fixture
def rater(db):
    return User().createUser("rater", "password", "R", "R", "rater@example.com")


def _req(server, user, path, method="GET", status=200, body=None, **params):
    kwargs = {"body": json.dumps(body), "type": "application/json"} if body is not None else {}
    resp = server.request(path=f"/bids_hive/qc{path}", method=method, user=user, params=params, **kwargs)
    assertStatus(resp, status)
    return resp.json


def _create(server, user, status=200, rule=RULE, **params):
    return _req(server, user, "", "POST", status, source="regola", rule=json.dumps(rule),
                **{"name": "QC", **params})


def _grant(user, level=AccessType.READ):
    for folder in Folder().find({}):
        Folder().setUserAccess(folder, user, level, save=True)


def _post(server, user, qc, case, status=200, **body):
    """Esito con la revision del caso appena letto (se il chiamante non la impone)."""
    if status == 200 or "revision" not in body:
        resp = server.request(path=f"/bids_hive/qc/{qc}/case/{case}", user=user)
        body.setdefault("revision", (resp.json or {}).get("revision"))
    return _req(server, user, f"/{qc}/case/{case}/outcome", "POST", status, body)


def _setup(server, admin, rater):
    qc = _create(server, admin)["id"]
    _req(server, admin, f"/{qc}/raters", "PUT", userIds=json.dumps([str(rater["_id"])]))
    _grant(rater)
    return qc, _req(server, rater, f"/{qc}/cases")[0]["id"]


def test_rule_dry_run(server, admin, ds):
    _, _, items = ds
    out = _create(server, admin, dryRun=True)
    assert [c["sub"] for c in out["cases"]] == ["sub-01"]
    layers = out["cases"][0]["layers"]
    assert [(la["role"], la["itemId"]) for la in layers] == [
        ("base", str(items["sub-01", "T1w"]["_id"])), ("overlay", str(items["sub-01", "T2w"]["_id"])),
        ("labels", str(items["sub-01", "dseg"]["_id"]))]
    assert {(m["sub"], m["overlay"], m["reason"], m["count"]) for m in out["missing"]} == {
        ("sub-02", 0, "missing", 0), ("sub-03", 0, "ambiguous", 2)}
    assert _req(server, admin, "") == []  # niente salvato

    optional = {**RULE, "overlays": [{**RULE["overlays"][0], "optional": True}]}
    assert len(_create(server, admin, rule=optional, dryRun=True)["cases"]) == 3


@pytest.mark.parametrize("rule", [
    {}, {"base": {"suffix": "T1.*"}}, {"base": {"suffix": "T1w"}, "overlays": [{"suffix": "dseg", "pipeline": ".."}]},
    {"base": {"suffix": "T1w"}, "overlays": [{"suffix": "dseg", "role": "base"}]},
    {"base": {"suffix": "T1w"}, "extra": 1},
])
def test_invalid_rule(server, admin, rule):
    _create(server, admin, 400, rule=rule, dryRun=True)


def test_key_unique_and_empty(server, admin, ds):
    _create(server, admin, key="abc")
    _create(server, admin, 400, key="abc")
    _create(server, admin, 400, key="a-b")
    _create(server, admin, 400, rule={"base": {"suffix": "FLAIR"}})


def test_permissions_every_route(server, admin, user, rater, ds):
    qc, case = _setup(server, admin, rater)
    routes = [("GET", f"/{qc}"), ("GET", f"/{qc}/cases"), ("GET", f"/{qc}/case/{case}"),
              ("POST", f"/{qc}/case/{case}/outcome"), ("PUT", f"/{qc}/raters"), ("PUT", f"/{qc}/close"),
              ("DELETE", f"/{qc}")]
    for method, path in routes:
        kwargs = {"userIds": "[]"} if path.endswith("raters") else {}
        body = {"outcome": "pass"} if method == "POST" else None
        _req(server, None, path, method, 401, body, **kwargs)
        _req(server, user, path, method, 403, body, **kwargs)
        if method in ("PUT", "DELETE"):  # solo ADMIN sull'insieme
            _req(server, rater, path, method, 403, **kwargs)
    _req(server, None, "", status=401)
    assert _req(server, user, "") == []
    assert [s["id"] for s in _req(server, rater, "")] == [qc]
    # chi non legge i file non crea casi
    assert _create(server, user, dryRun=True) == {"cases": [], "missing": []}
    _create(server, None, 401)

    info = _req(server, rater, f"/{qc}")
    assert (info["canSeeAll"], info["hidden"]) == (False, 0)
    assert "missing" not in info and "source" not in info
    got = _req(server, rater, f"/{qc}/case/{case}")
    assert got["sub"] == "sub-01" and got["myOutcome"] is None and got["reportItemId"] is None
    assert got["layers"][0]["name"] == "sub-01_ses-01_run-1_T1w.nii.gz"
    assert "outcomes" not in got
    assert got["setStatus"] == "open" and got["reasons"] == info["reasons"]

    # un caso di un altro insieme non si legge attraverso questo
    other = _create(server, admin, key="other")["id"]
    _req(server, admin, f"/{other}/case/{case}", status=404)


def test_read_revoked_on_one_file(server, admin, rater, ds):
    qc, case = _setup(server, admin, rater)
    deriv = _folder(_folder(ds[0], "derivatives", admin), "lstai", admin)
    anat = _folder(_folder(_folder(deriv, "sub-01", admin), "ses-01", admin), "anat", admin)
    Folder().setUserAccess(Folder().load(anat["_id"], force=True), rater, None, save=True)

    assert _req(server, rater, f"/{qc}/cases") == []
    _req(server, rater, f"/{qc}/case/{case}", status=404)
    _req(server, rater, f"/{qc}/case/{case}/outcome", "POST", 404, {"outcome": "pass"})
    info = _req(server, rater, f"/{qc}")
    assert info["hidden"] == 1 and "sub-01" not in json.dumps(info)


def test_outcomes_blind_stale_and_closed(server, admin, rater, ds):
    qc, case = _setup(server, admin, rater)
    path = f"/{qc}/case/{case}"

    def save(user, status=200, **body):
        return _post(server, user, qc, case, status, **body)

    for bad in ({}, {"outcome": "ok"}, {"outcome": "fail", "reasons": ["nope"]},
                {"outcome": "fail", "reasons": "motion"}, {"outcome": "pass", "note": "x" * 1001},
                {"outcome": "pass", "note": 1}):
        save(rater, 400, **bad)

    save(rater, outcome="fail", reasons=["motion"])
    mine = save(rater, outcome="review", reasons=["motion"], note="n")
    assert mine == {"outcome": "review", "reasons": ["motion"], "note": "n", "stale": False}
    save(admin, outcome="pass")
    save(rater, 409, outcome="pass", revision="old")
    save(rater, 409, outcome="pass", revision=None)
    seen = _req(server, rater, path)["revision"]

    assert _req(server, rater, f"/{qc}/cases")[0]["myOutcome"] == mine
    got = _req(server, rater, path)
    assert got["myOutcome"] == mine and "outcomes" not in got
    got = _req(server, admin, path)
    assert got["myOutcome"]["outcome"] == "pass"
    assert {o["userId"]: o["outcome"] for o in got["outcomes"]} == {
        str(rater["_id"]): "review", str(admin["_id"]): "pass"}

    # il file cambia: l'esito risulta vecchio
    item = ds[2]["sub-01", "T1w"]
    Upload().uploadFromFile(io.BytesIO(b"y"), 1, "new.nii.gz", parentType="item", parent=item, user=admin)
    assert _req(server, rater, path)["myOutcome"]["stale"] is True
    error = save(rater, 409, outcome="pass", revision=seen)
    assert error["message"] == "The case files changed since you opened it: reload the case."

    _req(server, admin, f"/{qc}/close", "PUT")
    assert save(rater, 400, outcome="pass")["message"] == "This review set is closed."
    got = _req(server, rater, path)
    assert len(got["outcomes"]) == 2 and got["setStatus"] == "closed"
    assert _req(server, rater, f"/{qc}")["canSeeAll"] is True

    _req(server, admin, f"/{qc}", "DELETE")
    _req(server, admin, f"/{qc}", status=400)
    from girder_bids_hive.models.qc import DiademaQcCase, DiademaQcOutcome
    assert DiademaQcCase().collection.count_documents({}) == 0
    assert DiademaQcOutcome().collection.count_documents({}) == 0


def test_custom_reason(server, admin, ds):
    qc = _create(server, admin, reasons=json.dumps([{"id": "ring", "label": "Ringing"}]))["id"]
    ids = [r["id"] for r in _req(server, admin, f"/{qc}")["reasons"]]
    assert ids[-1] == "ring" and "motion" in ids
    case = _req(server, admin, f"/{qc}/cases")[0]["id"]
    _post(server, admin, qc, case, outcome="fail", reasons=["ring"])
    _create(server, admin, 400, key="k2", reasons=json.dumps([{"id": "motion", "label": "dup"}]))


def test_derivatives_not_readable(server, user, ds):
    root, _, items = ds
    _grant(user)
    deriv = _folder(root, "derivatives", user)
    for folder in (deriv, _folder(deriv, "lstai", user)):
        Folder().setUserAccess(Folder().load(folder["_id"], force=True), user, None, save=True)
    out = _create(server, user, dryRun=True)
    assert out["cases"] == []
    assert ("sub-01", 1, "missing") in {(m["sub"], m["overlay"], m["reason"]) for m in out["missing"]}
    text = json.dumps(out)
    assert "dseg.nii" not in text and str(items["sub-01", "dseg"]["_id"]) not in text


@pytest.mark.parametrize("filters", [{}, {"run": "2"}])
def test_two_bases_overlay_without_run_is_ambiguous(server, admin, ds, filters):
    root, sessions, _ = ds
    anat = _folder(sessions["sub-01"], "anat", admin)
    _image(anat, admin, "sub-01_ses-01_run-2_T1w.nii.gz")
    out = _create(server, admin, dryRun=True, sub="01", **filters)
    assert out["cases"] == []
    bases = 1 if filters else 2
    assert [(m["overlay"], m["reason"]) for m in out["missing"]] == [(1, "ambiguous")] * bases
    # l'overlay che porta la run resta abbinato
    t2w = {**RULE, "overlays": RULE["overlays"][:1]}
    assert len(_create(server, admin, rule=t2w, dryRun=True, sub="01", **filters)["cases"]) == bases


def test_case_limit_and_name(server, admin, ds, monkeypatch):
    from girder_bids_hive import qc_sources

    _create(server, admin, 400, name="")
    _create(server, admin, name="", dryRun=True)
    monkeypatch.setattr(qc_sources, "MAX_CASES", 0)
    _create(server, admin, 400, dryRun=True)


def test_dataset_without_sessions(server, admin, fsAssetstore):
    root = _folder(admin, "DS2", admin, "user")
    Item().createItem("dataset_description.json", admin, root)
    _image(_folder(_folder(root, "sub-01", admin), "anat", admin), admin, "sub-01_T1w.nii.gz")
    out = _folder(_folder(root, "derivatives", admin), "lstai", admin)
    _image(_folder(_folder(out, "sub-01", admin), "anat", admin), admin, "sub-01_dseg.nii.gz")
    rule = {**RULE, "overlays": RULE["overlays"][1:]}
    case = _create(server, admin, rule=rule, dryRun=True)["cases"][0]
    assert case["ses"] is None and [la["role"] for la in case["layers"]] == ["base", "labels"]


def test_raters(server, admin, rater, ds):
    qc, _ = _setup(server, admin, rater)

    def put(status=200, ids=()):
        return _req(server, admin, f"/{qc}/raters", "PUT", status, userIds=json.dumps(list(ids)))

    for bad in ("0" * 24, "x", 3):
        put(400, [bad])
    _req(server, admin, f"/{qc}/close", "PUT")
    assert put(ids=[str(admin["_id"]), str(rater["_id"])])["raters"] == [str(rater["_id"])]
    assert put()["raters"] == []
    info = _req(server, admin, f"/{qc}")  # il creatore resta ADMIN e l'insieme resta chiuso
    assert info["status"] == "closed"
    put()
    _req(server, rater, f"/{qc}", status=403)


def test_duplicate_key_race_partial_save_and_stored_document(server, admin, ds, monkeypatch):
    from girder_bids_hive import qc
    from girder_bids_hive.models.qc import DiademaQcCase, DiademaQcSet

    monkeypatch.setattr(qc, "MAX_STORED_MISSING", 1)
    _create(server, admin, key="abc", sub="01,02,03", ses="01")
    doc = DiademaQcSet().findOne({"key": "abc"})
    assert (len(doc["missing"]), doc["missingCount"]) == (1, 2)
    assert not {"sub", "ses"} & set(doc["source"]["filters"])
    _create(server, admin, 400, rule={"base": {"suffix": "T1w", "entities": {"sub": "01"}}}, dryRun=True)

    # due POST concorrenti: il controllo in validate non vede l'altro, decide l'indice unico
    with monkeypatch.context() as m:
        m.setattr(DiademaQcSet, "findOne", lambda *a, **kw: None)
        assert _create(server, admin, 400, key="abc")["message"] == "This key is already used by another review set."

    def fail(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(DiademaQcCase, "save", fail)
    resp = server.request(path="/bids_hive/qc", method="POST", user=admin, exception=True,
                          params={"source": "regola", "rule": json.dumps(RULE), "name": "QC", "key": "partial"})
    assertStatus(resp, 500)
    assert DiademaQcSet().findOne({"key": "partial"}) is None


def _export(server, user, qc, status=200):
    resp = server.request(path=f"/bids_hive/qc/{qc}/export", user=user, isJson=status != 200)
    assertStatus(resp, status)
    return resp


def _rows(server, user, qc):
    return list(csv.DictReader(io.StringIO(getResponseBody(_export(server, user, qc)))))


def test_export_blind_notes_and_unreadable(server, admin, user, rater, ds):
    qc, case = _setup(server, admin, rater)
    _post(server, admin, qc, case, outcome="pass", note="secret-note")
    _post(server, rater, qc, case, outcome="pass")
    _post(server, rater, qc, case, outcome="fail", reasons=["motion", "artifact"], note="secret-note")
    _export(server, None, qc, 401)
    _export(server, user, qc, 403)
    # il link della pagina: solo cookie, nessun header
    cookie = f"girderToken={Token().createToken(rater)['_id']}"
    resp = server.request(path=f"/bids_hive/qc/{qc}/export", cookie=cookie, isJson=False)
    assertStatusOk(resp)
    assert str(rater["_id"]) in getResponseBody(resp)

    resp = _export(server, rater, qc)
    assert resp.headers["Content-Disposition"].endswith(f'filename="qc-{_req(server, rater, f"/{qc}")["key"]}.csv"')
    assert "secret-note" not in getResponseBody(resp)
    (row,) = _rows(server, rater, qc)  # cieca: solo il proprio, solo l'ultimo
    assert list(row) == ["participant_id", "session_id", "case", "rater", "rater_login", "outcome", "reasons",
                         "stale", "date", "case_id"]
    assert [row[k] for k in list(row)[:8]] == [
        "sub-01", "ses-01", "1", str(rater["_id"]), "rater", "fail", "motion;artifact", "false"]
    assert row["case_id"] == case
    assert {r["rater"] for r in _rows(server, admin, qc)} == {str(admin["_id"]), str(rater["_id"])}
    _req(server, admin, f"/{qc}/close", "PUT")
    assert {r["rater_login"] for r in _rows(server, rater, qc)} == {"admin", "rater"}
    # login di un valutatore che chi scarica non puo' leggere: vuoto
    User().update({"_id": admin["_id"]}, {"$set": {"public": False}}, multi=False)
    User().setUserAccess(User().load(admin["_id"], force=True), rater, None, save=True)
    assert {r["rater_login"] for r in _rows(server, rater, qc)} == {"", "rater"}

    Folder().setUserAccess(Folder().load(ds[1]["sub-01"]["_id"], force=True), rater, None, save=True)
    anat = _folder(ds[1]["sub-01"], "anat", admin)
    Folder().setUserAccess(Folder().load(anat["_id"], force=True), rater, None, save=True)
    assert _rows(server, rater, qc) == []
    assert "sub-01" not in getResponseBody(_export(server, rater, qc))


def test_export_formula_prefix(server, admin, ds):
    from girder_bids_hive.models.qc import DiademaQcCase

    qc = _create(server, admin)["id"]
    case = _req(server, admin, f"/{qc}/cases")[0]["id"]
    _post(server, admin, qc, case, outcome="pass")
    DiademaQcCase().update({}, {"$set": {"sub": "=cmd()"}})
    assert _rows(server, admin, qc)[0]["participant_id"] == "'=cmd()"


def _qc_files(root, user):
    deriv = Folder().findOne({"parentId": root["_id"], "name": "derivatives"})
    folder = Folder().findOne({"parentId": deriv["_id"], "name": "qc"})
    out = {}
    for item in Folder().childItems(folder) if folder else []:
        files = list(Item().childFiles(item))
        assert len(files) == 1
        with File().open(files[0]) as f:
            out[item["name"]] = f.read().decode()
    return out


def test_derivatives(server, admin, rater, ds):
    root = ds[0]
    qc, case = _setup(server, admin, rater)
    _post(server, rater, qc, case, outcome="fail", reasons=["motion"], note="secret-note")
    path = f"/{qc}/derivatives"
    _req(server, admin, path, "POST", 400)  # aperto
    _req(server, admin, f"/{qc}/close", "PUT")
    _req(server, None, path, "POST", 401)
    _req(server, rater, path, "POST", 403)  # READ sull'insieme non basta

    # ADMIN sull'insieme ma senza WRITE su derivatives/
    from girder_bids_hive.models.qc import DiademaQcSet

    acl = DiademaQcSet().load(qc, force=True)
    DiademaQcSet().setUserAccess(acl, rater, AccessType.ADMIN, save=True)
    _req(server, rater, path, "POST", 403)
    assert _qc_files(root, admin) == {}

    key = _req(server, admin, f"/{qc}")["key"]
    out = _req(server, admin, path, "POST")
    assert out["rows"] == 1
    files = _qc_files(root, admin)
    tsv = f"qc-{key}_outcomes.tsv"
    assert set(files) == {"dataset_description.json", ".bidsignore", tsv, f"qc-{key}_outcomes.json"}
    description = json.loads(files["dataset_description.json"])
    assert description["DatasetType"] == "derivative" and description["GeneratedBy"][0]["Name"] == "BIDS Hive QC"
    header, line = files[tsv].splitlines()
    assert header.split("\t")[:2] == ["participant_id", "session_id"]
    assert line.split("\t")[:6] == ["sub-01", "ses-01", "1", str(rater["_id"]), "fail", "motion"]
    assert line.split("\t")[-1] == case and "rater_login" not in header
    assert description["GeneratedBy"][0]["Version"]
    sidecar = json.loads(files[f"qc-{key}_outcomes.json"])
    assert set(header.split("\t")) <= set(sidecar) and "not blinded" in sidecar["Description"]
    assert "secret-note" not in json.dumps(files)

    # seconda scrittura: stessi item, un file ciascuno, descrizione dell'utente intatta
    item = Item().findOne({"name": "dataset_description.json", "folderId": ObjectId(out["folderId"])})
    File().remove(next(Item().childFiles(item)))
    Upload().uploadFromFile(io.BytesIO(b"{}"), 2, "dataset_description.json", "item", item, admin)
    _req(server, admin, path, "POST")
    again = _qc_files(root, admin)
    assert set(again) == set(files) and again["dataset_description.json"] == "{}" and again[tsv] == files[tsv]


def _set_text(folder_id, name, text, user):
    item = Item().findOne({"folderId": ObjectId(folder_id), "name": name})
    if item:
        File().remove(next(Item().childFiles(item)))
    else:
        item = Item().createItem(name, user, Folder().load(folder_id, force=True))
    Upload().uploadFromFile(io.BytesIO(text.encode()), len(text), name, "item", item, user)


def _closed(server, admin, rater, **params):
    qc = _create(server, admin, **params)["id"]
    _req(server, admin, f"/{qc}/raters", "PUT", userIds=json.dumps([str(rater["_id"])]))
    case = _req(server, admin, f"/{qc}/cases")[0]["id"]
    _post(server, admin, qc, case, outcome="pass")
    _req(server, admin, f"/{qc}/close", "PUT")
    return qc


def test_derivatives_rewrite_is_safe(server, admin, rater, ds):
    from girder_bids_hive.models.qc import DiademaQcSet

    root, sessions, _ = ds
    qc = _closed(server, admin, rater, key="abc")
    folder = _folder(_folder(root, "derivatives", admin), "qc", admin)
    _set_text(str(folder["_id"]), ".bidsignore", "mine/\n", admin)
    _req(server, admin, f"/{qc}/derivatives", "POST")
    files = _qc_files(root, admin)
    assert files[".bidsignore"].splitlines() == ["mine/", "qc-*_outcomes.*"]
    assert json.loads(files["qc-abc_outcomes.json"])["setId"] == qc

    _set_text(str(folder["_id"]), "qc-abc_outcomes.tsv", "dirty", admin)
    _req(server, admin, f"/{qc}/derivatives", "POST")
    assert _qc_files(root, admin) == files

    # ADMIN dell'insieme con WRITE, ma senza un caso: niente file parziale
    _grant(rater, AccessType.WRITE)
    DiademaQcSet().setUserAccess(DiademaQcSet().load(qc, force=True), rater, AccessType.ADMIN, save=True)
    anat = _folder(sessions["sub-01"], "anat", admin)
    Folder().setUserAccess(Folder().load(anat["_id"], force=True), rater, None, save=True)
    error = _req(server, rater, f"/{qc}/derivatives", "POST", 403)
    assert error["message"] == ("You cannot read 1 case of this set, or it no longer exists: "
                                "nothing was written.")
    assert _qc_files(root, admin) == files

    # key riusata dopo la cancellazione
    _req(server, admin, f"/{qc}", "DELETE")
    other = _closed(server, admin, rater, key="abc")
    _req(server, admin, f"/{other}/derivatives", "POST", 409)
    assert _qc_files(root, admin) == files

    # tabella senza sidecar: non si sovrascrive
    sidecar = Item().findOne({"folderId": folder["_id"], "name": "qc-abc_outcomes.json"})
    Item().remove(sidecar)
    error = _req(server, admin, f"/{other}/derivatives", "POST", 409)
    assert "has no sidecar" in error["message"]
