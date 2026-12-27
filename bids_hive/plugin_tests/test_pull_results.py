"""
Test F1.c1 (passo 3): endpoint dei risultati del job pull (design F1.c, sezione 4).

    POST /bids_hive/job/:jobId/derivative?name=&datatype=   (corpo grezzo octet-stream)
    POST /bids_hive/job/:jobId/results                       (JSON {"results", "items"})

Descrivono il comportamento CORRETTO: le rotte non esistono ancora, i test falliscono.
Il dispatch non esiste ancora: il job pull viene creato a mano (`_pull_job` di test_pull_dispatch),
preso con il VERO endpoint di claim (cosi' il job token e' quello registrato) e legato alla
sessione scrivendo a mano `diadema.mriqc.job_id/status`.

Numeri = sezione 7 del design: 15 (derivato), 16 (radice), 17 (risultati), 18 (rifiuti, nomi,
datatype, item fuori sessione), 19 (idempotenza); in piu' cap di dimensione e perdita di WRITE.

Assunzione da confermare con lo sviluppatore: il cap e' la costante di modulo
`girder_bids_hive.rest._MAX_DERIVATIVE_BYTES` (monkeypatchata qui a pochi byte).

Solo dati sintetici.
"""

import json

import pytest

pytestmark = [
    pytest.mark.plugin("jobs"),
    pytest.mark.plugin("worker"),
    pytest.mark.plugin("bids_hive"),
]

from bson import ObjectId
from girder.constants import AccessType
from girder.models.file import File
from girder.models.folder import Folder
from girder.models.item import Item
from girder.models.user import User
from girder_jobs.models.job import Job

# fixture (incluse le autouse) e helper dei test precedenti
from .test_batch import _make_dataset
from .test_pull_dispatch import (  # noqa: F401
    TOOL,
    _item_status,
    _pull_job,
    _put,
    _sess,
    session,
)
from .test_pull_jobs import (  # noqa: F401
    CANCELED,
    ERROR,
    SUCCESS,
    _claim,
    _expire_lease,
    _key_token,
    _make_worker,
    _reload,
    _token_alive,
    _worker_api_url,
    admin_user,
    outsider,
    owner,
    worker,
    worker2,
)

OCTET = "application/octet-stream"


# ── helper ───────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _assetstore(fsAssetstore):
    """L'upload del derivato scrive su un assetstore filesystem."""


def _running(server, owner, worker, folder, root_id=None):
    """Job pull legato alla sessione e preso dal worker col claim reale -> (job, body del claim)."""
    job = _pull_job(owner, folder)
    if root_id is not None:
        Job().update({"_id": job["_id"]}, {"$set": {"diademaDerivativesRootId": str(root_id)}})
    body = _claim(server, _key_token(worker)).json
    assert body["job"]["_id"] == str(job["_id"])
    return _reload(job), body


def _derivative(server, job_id, token, name="sub-001_ses-01_T1w.json", datatype="anat",
                body=b'{"qc": 1}', user=None):
    return server.request(
        path=f"/bids_hive/job/{job_id}/derivative",
        method="POST",
        token=token,
        user=user,
        params={"name": name, "datatype": datatype},
        body=body,
        type=OCTET,
        exception=True,
    )


def _results(server, job_id, token, payload, user=None, raw=None):
    return server.request(
        path=f"/bids_hive/job/{job_id}/results",
        method="POST",
        token=token,
        user=user,
        body=raw if raw is not None else json.dumps(payload),
        type="application/json",
        exception=True,
    )


def _routed(resp):
    """True se la rotta esiste: senza rotta il 400 generico 'No matching route' falserebbe i test 400."""
    return "No matching route" not in (resp.json or {}).get("message", "")


def _state():
    """Istantanea dell'intero DB dati: confrontarla prima/dopo prova che non e' stato scritto nulla."""
    return {
        "folders": list(Folder().find(sort=[("_id", 1)])),
        "items": list(Item().find(sort=[("_id", 1)])),
        "files": list(File().find(sort=[("_id", 1)])),
    }


def _child(parent, name, parent_type="folder"):
    return Folder().findOne(
        {"parentId": parent["_id"], "parentCollection": parent_type, "name": name}
    )


def _walk(root, names, parent_type="folder"):
    cur, ptype = root, parent_type
    for n in names:
        cur = _child(cur, n, ptype)
        ptype = "folder"
        if cur is None:
            return None
    return cur


def _content(item):
    files = list(Item().childFiles(item))
    assert len(files) == 1
    with File().open(files[0]) as fh:
        return fh.read()


def _dataset_root():
    return Folder().findOne({"name": "BIDSDataset"})


def _payload(item):
    return {"results": {"qc": 1.5}, "items": {str(item["_id"]): {"snr": 3, "cjv": None}}}


# ── 18: rifiuti comuni alle due rotte ────────────────────────────────────────
# Righe della sezione 4: senza token 401; sessione utente del proprietario / admin / altro token
# 403; token di un altro job 403; createJobToken non registrato 403; job inesistente o non pull
# 403; id non valido 400; job CANCELED 409; SUCCESS/ERROR o rimesso in coda (token revocato) 401;
# sessione rilanciata (job_id diverso) 409; stato sessione non attivo ne' completed 409.


def _c_anonymous(ctx):
    return ctx["job"]["_id"], None, None, "401 Unauthorized"


def _c_owner_session(ctx):
    return ctx["job"]["_id"], None, ctx["owner"], "403 Forbidden"


def _c_admin(ctx):
    return ctx["job"]["_id"], None, ctx["admin"], "403 Forbidden"


def _c_other_job_token(ctx):
    other = Job().createJob(
        title="t", type="diadema_mriqc", user=ctx["owner"], handler="diadema_pull",
        otherFields={"diademaCaps": ["mriqc"]},
    )
    Job().scheduleJob(Job().load(other["_id"], force=True))
    body2 = _claim(ctx["server"], _key_token(ctx["worker2"])).json
    assert body2["job"]["_id"] == str(other["_id"])
    return ctx["job"]["_id"], body2["jobToken"], None, "403 Forbidden"


def _c_unregistered_token(ctx):
    tok = Job().createJobToken(ctx["job"])  # stesso scope, ma non registrato nel job
    return ctx["job"]["_id"], str(tok["_id"]), None, "403 Forbidden"


def _c_missing_job(ctx):
    return ObjectId(), ctx["body"]["jobToken"], None, "403 Forbidden"


def _c_not_pull_job(ctx):
    celery = Job().createJob(title="t", type="diadema_mriqc", user=ctx["owner"],
                             handler="worker_handler")
    tok = Job().createJobToken(celery)
    return celery["_id"], str(tok["_id"]), None, "403 Forbidden"


def _c_bad_id(ctx):
    return "non-un-objectid", ctx["body"]["jobToken"], None, "400 Bad Request"


def _c_canceled(ctx):
    Job().cancelJob(_reload(ctx["job"]))  # il job token resta valido (design sez. 4)
    return ctx["job"]["_id"], ctx["body"]["jobToken"], None, "409 Conflict"


def _c_finished(final):
    def _case(ctx):
        _put(ctx["server"], ctx["body"]["jobToken"], ctx["job"], status=final)
        assert not _token_alive(ctx["body"]["jobToken"])
        return ctx["job"]["_id"], ctx["body"]["jobToken"], None, "401 Unauthorized"
    return _case


def _c_requeued(ctx):
    _expire_lease(ctx["job"])
    # claim con capacita' incompatibili: gira il reaper, il job torna QUEUED, token revocati
    _claim(ctx["server"], _key_token(ctx["worker"]), caps=("gpu",))
    assert not _token_alive(ctx["body"]["jobToken"])
    return ctx["job"]["_id"], ctx["body"]["jobToken"], None, "401 Unauthorized"


def _c_relaunched(ctx):
    _pull_job(ctx["owner"], ctx["folder"])  # la sessione punta a un nuovo job_id
    return ctx["job"]["_id"], ctx["body"]["jobToken"], None, "409 Conflict"


def _c_session_state(status):
    def _case(ctx):
        Folder().update({"_id": ctx["folder"]["_id"]},
                        {"$set": {f"diadema.{TOOL}.status": status}})
        return ctx["job"]["_id"], ctx["body"]["jobToken"], None, "409 Conflict"
    return _case


_REJECTIONS = {
    "anonymous-401": _c_anonymous,
    "owner-session-403": _c_owner_session,
    "admin-403": _c_admin,
    "other-job-token-403": _c_other_job_token,
    "unregistered-job-token-403": _c_unregistered_token,
    "missing-job-403": _c_missing_job,
    "non-pull-job-403": _c_not_pull_job,
    "bad-id-400": _c_bad_id,
    "canceled-409": _c_canceled,
    "success-401": _c_finished(SUCCESS),
    "error-401": _c_finished(ERROR),
    "requeued-401": _c_requeued,
    "relaunched-409": _c_relaunched,
    "session-error-409": _c_session_state("error"),
    "session-cancelled-409": _c_session_state("cancelled"),
    "session-no-status-409": _c_session_state("idle"),
}


@pytest.mark.parametrize("route", ["derivative", "results"])
@pytest.mark.parametrize("case", list(_REJECTIONS))
def test_rejections_write_nothing(server, owner, admin_user, worker, worker2, session, route, case):
    """18: ogni riga di rifiuto della sezione 4, su entrambe le rotte; nessuna scrittura."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    ctx = {"server": server, "owner": owner, "admin": admin_user, "worker": worker,
           "worker2": worker2, "folder": folder, "job": job, "body": body}
    job_id, token, user, expected = _REJECTIONS[case](ctx)

    before = _state()
    sess_before = _sess(folder)
    if route == "derivative":
        resp = _derivative(server, job_id, token, user=user)
    else:
        resp = _results(server, job_id, token, _payload(items[0]), user=user)

    assert _routed(resp)
    assert resp.status == expected
    assert _state() == before
    assert _sess(folder) == sess_before
    assert (_item_status(items[0]) or "") != "completed"
    assert _walk(_dataset_root(), ["derivatives"]) is None


# ── 18: validazione dei parametri ────────────────────────────────────────────


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".nascosto", "-x", "a b", "a\\b", "x" * 256, "report.html\n"])
def test_derivative_invalid_name_is_400(server, owner, worker, session, name):
    """18: nome non conforme a ^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$ -> 400, nulla scritto."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"], name=name)

    assert _routed(resp)
    assert resp.status == "400 Bad Request"
    assert _state() == before


def test_derivative_name_boundary_is_accepted(server, owner, worker, session):
    """18: 1 e 255 caratteri validi sono accettati."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    prefix = "sub-001_ses-01_"
    for name in (prefix + "a", prefix + "b" * (255 - len(prefix))):
        assert _derivative(server, job["_id"], body["jobToken"], name=name).status == "200 OK"


@pytest.mark.parametrize("name", ["a.json", "sub-002_ses-01_T1w.json", "sub-001_ses-02_T1w.json", "sub-001_T1w.json"])
def test_derivative_name_without_the_job_sub_ses_is_400(server, owner, worker, session, name):
    """BIDS: il nome di ogni derivato comincia con le entita' sub/ses del job."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    before = _state()
    resp = _derivative(server, job["_id"], body["jobToken"], name=name)
    assert resp.status == "400 Bad Request" and "sub-001_ses-01_" in resp.json["message"]
    assert _state() == before


@pytest.mark.parametrize("datatype", ["bogus", "", "ANAT", "../anat", "anat/x", "fmap"])
def test_derivative_invalid_datatype_is_400(server, owner, worker, session, datatype):
    """18: datatype fuori da {anat, func, dwi, perf, report, logs} -> 400, nulla scritto."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"], datatype=datatype)

    assert _routed(resp)
    assert resp.status == "400 Bad Request"
    assert _state() == before


@pytest.mark.parametrize("datatype", ["anat", "func", "dwi", "perf", "report", "logs"])
def test_derivative_valid_datatypes(server, owner, worker, session, datatype):
    """18: i datatype ammessi e la loro collocazione BIDS (report e logs fuori da sub/ses)."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)

    resp = _derivative(server, job["_id"], body["jobToken"], datatype=datatype)

    assert resp.status == "200 OK"
    # BIDS-Derivatives: report alla radice della pipeline, log in logs/ (in .bidsignore), il resto sotto sub/ses
    path = {"report": [], "logs": ["logs"]}.get(datatype, ["sub-001", "ses-01", datatype])
    parent = _walk(_dataset_root(), ["derivatives", "mriqc", *path])
    assert parent is not None
    assert Item().findOne({"folderId": parent["_id"], "name": "sub-001_ses-01_T1w.json"}) is not None


def test_derivative_size_cap(server, owner, worker, session, monkeypatch):
    """18: Content-Length oltre il cap -> rifiutato senza scrivere; esattamente al cap -> 200.

    Il cap e' ridotto a 10 byte (`_MAX_DERIVATIVE_BYTES`, nome assunto). Il codice esatto
    (400 o 413) non e' fissato dal design: si accettano entrambi. Il caso "Content-Length assente"
    non e' testabile con `server.request` (lo imposta sempre).
    """
    from girder_bids_hive import rest

    monkeypatch.setattr(rest, "_MAX_DERIVATIVE_BYTES", 10, raising=False)
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"], body=b"x" * 11)

    assert _routed(resp)
    assert resp.status in ("400 Bad Request", "413 Request Entity Too Large")
    assert _state() == before

    ok = _derivative(server, job["_id"], body["jobToken"], body=b"x" * 10)
    assert ok.status == "200 OK"


# ── 15: caricamento del derivato ─────────────────────────────────────────────


def test_derivative_upload_creates_tree_under_dataset_root(server, owner, worker, session):
    """15: crea derivatives/mriqc/sub-001/ses-01/anat/<name> sotto la radice, con il contenuto inviato."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    content = b'{"snr": 1.25}\n\x00\xff'  # include byte non UTF-8: il corpo e' grezzo

    resp = _derivative(server, job["_id"], body["jobToken"], name="sub-001_ses-01_T1w.json",
                       body=content)

    assert resp.status == "200 OK"
    anat = _walk(_dataset_root(), ["derivatives", "mriqc", "sub-001", "ses-01", "anat"])
    assert anat is not None
    item = Item().findOne({"folderId": anat["_id"], "name": "sub-001_ses-01_T1w.json"})
    assert item is not None
    assert resp.json == {"item_id": str(item["_id"])}
    assert _content(item) == content
    # le cartelle le crea il proprietario del job, non il worker
    assert anat["creatorId"] == owner["_id"]


def test_derivative_second_upload_same_name_overwrites(server, owner, worker, session):
    """15: stesso nome -> stesso item, un solo file, contenuto nuovo."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)

    first = _derivative(server, job["_id"], body["jobToken"], body=b"uno").json["item_id"]
    second = _derivative(server, job["_id"], body["jobToken"], body=b"due!").json["item_id"]

    assert first == second
    items = list(Item().find({"name": "sub-001_ses-01_T1w.json"}))
    assert len(items) == 1
    assert _content(items[0]) == b"due!"


# ── 16: risoluzione della radice ─────────────────────────────────────────────


def test_root_is_nearest_dataset_description_ancestor(server, owner, worker, session):
    """16: la radice e' l'antenato piu' vicino con dataset_description.json."""
    folder, _ = session
    # dataset annidato: BIDSDataset/nested con proprio dataset_description.json, sessione dentro
    root = _dataset_root()
    nested = Folder().createFolder(root, "nested", parentType="folder", creator=owner)
    Item().createItem("dataset_description.json", owner, nested)
    sub = Folder().createFolder(nested, "sub-001", parentType="folder", creator=owner)
    ses = Folder().createFolder(sub, "ses-01", parentType="folder", creator=owner)
    anat = Folder().createFolder(ses, "anat", parentType="folder", creator=owner)
    Item().createItem("sub-001_ses-01_T1w.nii.gz", owner, anat)
    job, body = _running(server, owner, worker, ses)

    assert _derivative(server, job["_id"], body["jobToken"]).status == "200 OK"

    assert _walk(nested, ["derivatives", "mriqc", "sub-001", "ses-01", "anat"]) is not None
    assert _walk(root, ["derivatives"]) is None


def test_job_outside_a_bids_dataset_cannot_upload(server, owner, worker, session):
    """16: un job il cui dataset non ha piu' dataset_description.json non scrive nulla altrove."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    Item().remove(Item().findOne({"folderId": _dataset_root()["_id"], "name": "dataset_description.json"}))

    resp = _derivative(server, job["_id"], body["jobToken"])

    assert resp.status == "400 Bad Request", resp.json
    assert "not inside a BIDS dataset" in resp.json["message"]
    assert Folder().findOne({"name": "derivatives"}) is None


def test_derivatives_root_id_equal_to_the_automatic_one_is_accepted(server, owner, worker, session):
    """16: `diademaDerivativesRootId` del job uguale alla radice automatica."""
    job, body = _running(server, owner, worker, session[0], root_id=_dataset_root()["_id"])

    assert _derivative(server, job["_id"], body["jobToken"]).status == "200 OK"

    assert _walk(_dataset_root(), ["derivatives", "mriqc", "sub-001", "ses-01", "anat"]) is not None


@pytest.mark.parametrize("where", ["altrove", "antenato"])
def test_invalid_derivatives_root_id_is_400_at_upload(server, owner, worker, session, where):
    """La radice esplicita si ricontrolla all'upload (job accodati prima della regola)."""
    folder, _ = session
    if where == "antenato":  # dataset annidato: la radice del job non e' piu' la piu' vicina
        other = _dataset_root()
        Item().createItem("dataset_description.json", owner, Folder().load(folder["parentId"], force=True))
    else:
        other = Folder().createFolder(owner, "ElsewhereRoot", parentType="user", creator=owner)
        Item().createItem("dataset_description.json", owner, other)
    job, body = _running(server, owner, worker, folder, root_id=other["_id"])
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"])

    assert resp.status == "400 Bad Request", resp.json
    assert "derivativesRootId must be" in resp.json["message"]
    assert _state() == before


def test_derivative_dataset_is_400_at_upload(server, owner, worker, session):
    """Job di sessione accodato prima della regola: niente scrittura in un dataset derivato."""
    job, body = _running(server, owner, worker, session[0])
    Folder().update({"_id": _dataset_root()["_id"]},
                    {"$set": {"bids.description.DatasetType": "derivative"}}, multi=False)
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"])

    assert resp.status == "400 Bad Request", resp.json
    assert "derivative dataset" in resp.json["message"]
    assert _state() == before


def test_derivative_dataset_rejects_results_before_writing(server, owner, worker, session):
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    Folder().update({"_id": _dataset_root()["_id"]},
                    {"$set": {"bids.description.DatasetType": "derivative"}}, multi=False)
    before = _state()

    resp = _results(server, job["_id"], body["jobToken"], _payload(items[0]))

    assert resp.status == "400 Bad Request", resp.json
    assert "derivative dataset" in resp.json["message"]
    assert _state() == before


def test_owner_lost_write_on_root_is_403(server, owner, outsider, worker, session):
    """Il proprietario ha perso WRITE sulla radice dopo il lancio -> 403, nulla scritto."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    root = _dataset_root()
    Folder().setUserAccess(root, owner, AccessType.READ, save=True)
    # owner e' il primo utente creato, quindi admin: per un admin WRITE e' sempre vero
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"])

    assert resp.status == "403 Forbidden"
    assert _state() == before


def test_owner_lost_write_on_derivatives_root_id_is_403(server, owner, outsider, worker, session):
    """Come sopra con radice esplicita: il controllo e' sul permesso al momento dell'upload."""
    folder, _ = session
    custom = _dataset_root()
    job, body = _running(server, owner, worker, folder, root_id=custom["_id"])
    Folder().setUserAccess(custom, owner, AccessType.READ, save=True)
    # owner e' il primo utente creato, quindi admin: per un admin WRITE e' sempre vero
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    before = _state()

    resp = _derivative(server, job["_id"], body["jobToken"])

    assert resp.status == "403 Forbidden"
    assert _state() == before


# ── 17: risultati ────────────────────────────────────────────────────────────


def test_results_complete_items_and_session(server, owner, worker, session):
    """17: item elencati completed con results, altro NIfTI senza stato, sessione completed."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    # NIfTI senza modalita' riconosciuta: il dispatch non lo mette in coda, qui non e' elencato
    unlisted = Item().createItem(
        "extra.nii.gz", owner, Folder().findOne({"name": "anat"}))

    resp = _results(server, job["_id"], body["jobToken"], _payload(items[0]))

    assert resp.status == "200 OK"
    listed = Item().load(items[0]["_id"], force=True)["diadema"][TOOL]
    assert listed["status"] == "completed"
    assert listed["results"] == {"snr": 3, "cjv": None}
    assert _item_status(unlisted) is None
    sess = _sess(folder)
    assert sess["status"] == "completed"
    assert sess["results"] == {"qc": 1.5}
    assert sess["job_id"] == str(job["_id"])


def test_results_skipped_item_ends_without_status(server, owner, worker, session):
    """17: un item NIfTI messo in coda col job ma assente da `items` (saltato dal worker) resta senza stato."""
    folder, items = session
    skipped = Item().createItem("extra_FLAIR.nii.gz", owner, Folder().findOne({"name": "anat"}))
    job, body = _running(server, owner, worker, folder)
    assert _item_status(skipped) == "running"

    assert _results(server, job["_id"], body["jobToken"], _payload(items[0])).status == "200 OK"

    assert _item_status(skipped) is None
    assert _item_status(items[0]) == "completed"
    assert _sess(folder)["status"] == "completed"


def test_success_after_results_keeps_completed_and_revokes_tokens(server, owner, worker, session):
    """17: dopo results, PUT SUCCESS lascia `completed` e revoca job token e altro token."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    _results(server, job["_id"], body["jobToken"], _payload(items[0]))

    assert _put(server, body["jobToken"], job, status=SUCCESS).status == "200 OK"

    assert _sess(folder)["status"] == "completed"
    assert _item_status(items[0]) == "completed"
    assert not _token_alive(body["jobToken"])


# ── 18: payload dei risultati ────────────────────────────────────────────────


def _other_session_item(owner):
    """NIfTI di un'altra sessione (sub-002/ses-01)."""
    _make_dataset(owner, subjects=("sub-002",), sessions=("ses-01",))
    return Item().findOne({"name": "sub-002_ses-01_T1w.nii.gz"})


@pytest.mark.parametrize("which", ["outside", "nonexistent", "malformed"])
def test_results_item_outside_session_is_400_and_atomic(server, owner, worker, session, which):
    """18: un itemId non della sessione -> 400 e NIENTE scritto, nemmeno gli item validi."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    bad = {"outside": str(_other_session_item(owner)["_id"]),
           "nonexistent": str(ObjectId()),
           "malformed": "non-un-id"}[which]
    payload = {"results": {"qc": 1}, "items": {str(items[0]["_id"]): {"a": 1}, bad: {"a": 2}}}
    before = _state()
    sess_before = _sess(folder)

    resp = _results(server, job["_id"], body["jobToken"], payload)

    assert _routed(resp)
    assert resp.status == "400 Bad Request"
    assert _state() == before
    assert _sess(folder) == sess_before


@pytest.mark.parametrize("raw", ["non json", "[]", '{"items": {}}', '{"results": {}}',
                                 '{"results": 1, "items": {}}', '{"results": {}, "items": []}'])
def test_results_malformed_body_is_400(server, owner, worker, session, raw):
    """18: corpo non JSON o senza `results`/`items` oggetto -> 400, nulla scritto."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    before = _state()

    resp = _results(server, job["_id"], body["jobToken"], None, raw=raw)

    assert _routed(resp)
    assert resp.status == "400 Bad Request"
    assert _state() == before
    assert _sess(folder)["status"] == "running"


# ── 19: idempotenza ──────────────────────────────────────────────────────────


def test_second_results_post_is_idempotent(server, owner, worker, session):
    """19: secondo POST dello stesso job a sessione completed -> 200, stato invariato."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    assert _results(server, job["_id"], body["jobToken"], _payload(items[0])).status == "200 OK"
    before = _state()

    again = _results(server, job["_id"], body["jobToken"], _payload(items[0]))

    assert again.status == "200 OK"
    assert _sess(folder)["status"] == "completed"
    assert _item_status(items[0]) == "completed"
    assert _state()["items"] == before["items"]


def test_incomplete_upload_is_400_and_keeps_previous_derivative(server, owner, worker, session,
                                                                monkeypatch):
    """Corpo piu' corto del Content-Length -> 400 e il derivato precedente resta intatto."""
    from girder.models.upload import Upload

    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    assert _derivative(server, job["_id"], body["jobToken"], body=b"uno").status == "200 OK"

    real = Upload.uploadFromFile

    def _short(self, obj, size, *args, **kwargs):
        return real(self, obj, size + 5, *args, **kwargs)  # dichiara piu' byte di quelli inviati

    monkeypatch.setattr(Upload, "uploadFromFile", _short)
    uploads_before = Upload().find({}).count()
    resp = _derivative(server, job["_id"], body["jobToken"], body=b"due")

    assert resp.status == "400 Bad Request"
    items = list(Item().find({"name": "sub-001_ses-01_T1w.json"}))
    assert len(items) == 1
    assert _content(items[0]) == b"uno"
    assert Upload().find({}).count() == uploads_before  # upload parziale annullato


def test_results_session_cancelled_after_guard_is_409_and_writes_no_item(server, owner, worker,
                                                                         session, monkeypatch):
    """Sessione cancellata tra guardia e scrittura -> 409 e nessun item completed."""
    from girder_bids_hive import rest

    folder, items = session
    job, body = _running(server, owner, worker, folder)
    real = rest._registered_pull_job

    def _guard_then_cancel(job_id):
        out = real(job_id)
        Folder().update({"_id": folder["_id"]}, {"$set": {f"diadema.{TOOL}.status": "cancelled"}})
        return out

    monkeypatch.setattr(rest, "_registered_pull_job", _guard_then_cancel)
    resp = _results(server, job["_id"], body["jobToken"], _payload(items[0]))

    assert resp.status == "409 Conflict"
    assert _item_status(items[0]) != "completed"
    assert "results" not in _sess(folder)


def test_results_uppercase_hex_item_id(server, owner, worker, session):
    """Un id item in esadecimale maiuscolo non provoca KeyError."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    payload = {"results": {}, "items": {str(items[0]["_id"]).upper(): {"a": 1}}}

    assert _results(server, job["_id"], body["jobToken"], payload).status == "200 OK"
    assert _item_status(items[0]) == "completed"


@pytest.mark.parametrize("where", ["results", "item"])
@pytest.mark.parametrize("key", ["$set", "a.b"])
def test_results_unsafe_keys_are_400_and_write_nothing(server, owner, worker, session, where, key):
    """Chiavi con '$' iniziale o '.' a qualsiasi livello -> 400, niente scritto."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    nested = {"ok": [{key: 1}]}
    payload = {"results": {"qc": 1}, "items": {str(items[0]["_id"]): {"a": 1}}}
    if where == "results":
        payload["results"] = nested
    else:
        payload["items"][str(items[0]["_id"])] = nested
    before = _state()

    resp = _results(server, job["_id"], body["jobToken"], payload)

    assert resp.status == "400 Bad Request"
    assert _state() == before
    assert _sess(folder)["status"] == "running"


# ── BIDS-Derivatives: descrizione della pipeline ────────────────────────────


def _text_of(folder, name):
    from girder.models.file import File

    item = Item().findOne({"folderId": folder["_id"], "name": name})
    if item is None:
        return None
    (f,) = list(Item().childFiles(item))
    with File().open(f) as fh:
        return fh.read().decode()


def test_results_write_dataset_description_and_bidsignore_once(server, owner, worker, session):
    """Ai risultati: derivatives/mriqc/dataset_description.json (derivative, GeneratedBy) e .bidsignore;
    una descrizione esistente non cambia versione."""
    folder, items = session
    job, body = _running(server, owner, worker, folder)
    payload = _payload(items[0])
    payload["results"]["mriqc_version"] = "MRIQC v24.0.2"  # come lo stampa `mriqc --version`
    assert _results(server, job["_id"], body["jobToken"], payload).status == "200 OK"

    pipeline = _walk(_dataset_root(), ["derivatives", "mriqc"])
    desc = json.loads(_text_of(pipeline, "dataset_description.json"))
    assert desc["DatasetType"] == "derivative" and desc["BIDSVersion"]
    assert desc["GeneratedBy"] == [{"Name": "mriqc", "Version": "24.0.2"}]
    assert _text_of(pipeline, ".bidsignore") == "logs/\n*.html\nfigures\n*+iqms.json\n*+iqms.parquet\ngroup_*.tsv\n*_stats.tsv\n"

    # secondo job con un'altra versione: la versione scritta non cambia (F4: i vecchi output restano suoi)
    job2, body2 = _running(server, owner, worker, folder)
    payload["results"]["mriqc_version"] = "99"
    _results(server, job2["_id"], body2["jobToken"], payload)
    assert json.loads(_text_of(pipeline, "dataset_description.json"))["GeneratedBy"][0]["Version"] == "24.0.2"
    assert len(list(Item().find({"folderId": pipeline["_id"], "name": "dataset_description.json"}))) == 1


@pytest.mark.parametrize("locked", ["sub-001", "ses-01", "anat"])
def test_upload_respects_the_acl_of_subfolders_below_the_pipeline(server, owner, worker, session, locked):
    """#56d: una sottocartella sub-/ses- gia' presente sotto la pipeline, resa di sola lettura, non si scrive."""
    folder, _ = session
    job, body = _running(server, owner, worker, folder)
    assert _derivative(server, job["_id"], body["jobToken"]).status == "200 OK"
    # owner e' il primo utente creato, quindi admin: per un admin WRITE e' sempre vero
    User().update({"_id": owner["_id"]}, {"$set": {"admin": False}})
    parent = Folder().findOne({"name": "mriqc", "parentCollection": "folder"})
    chain = []
    for name in ("sub-001", "ses-01", "anat"):
        parent = Folder().findOne({"parentId": parent["_id"], "name": name})
        chain.append(parent)
    for sub in chain[[c["name"] for c in chain].index(locked):]:
        Folder().setUserAccess(sub, owner, AccessType.READ, save=True)

    resp = _derivative(server, job["_id"], body["jobToken"], name="sub-001_ses-01_T2w.json")

    assert resp.status == "403 Forbidden", resp.json
    assert not Item().findOne({"name": "sub-001_ses-01_T2w.json"})
