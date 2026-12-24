"""
Test di base per BIDS Hive
──────────────────────────────────────────────────────────────────────────────
Usa pytest-girder per creare un server Girder in-process.

Esecuzione:
    pytest bids_hive/plugin_tests/ -v
──────────────────────────────────────────────────────────────────────────────
"""

import json

import pytest
from girder.exceptions import ValidationException
from girder.models.item import Item
from girder.models.folder import Folder
from girder.models.setting import Setting

from girder_jobs.models.job import Job

from .test_batch import approve

pytestmark = pytest.mark.plugin("bids_hive")

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def admin_user(admin):
    """Utente admin (fixture fornita da pytest-girder)."""
    return admin


@pytest.fixture
def user(user):
    """Utente normale (fixture fornita da pytest-girder)."""
    return user


# ── Test caricamento plugin ───────────────────────────────────────────────────


def test_plugin_loads(server):
    """Verifica che il plugin bids_hive si carichi e risponda sulla route corretta."""
    resp = server.request(path="/bids_hive/settings", method="GET")
    # 401 = autenticazione richiesta → plugin caricato (non 404)
    assert resp.status != "404 Not Found", "Il plugin bids_hive non è caricato"


# ── Test REST endpoint di lancio (solo livello sessione) ──────────────────────

_MISSING_ID = "507f1f77bcf86cd799439011"
_TOOLS = ("mriqc", "freesurfer", "lstai")


def _assert_no_route(resp):
    """Girder risponde a una route sconosciuta con 400 'No matching route' (non 404)."""
    assert resp.status == "400 Bad Request"
    assert "No matching route" in resp.json["message"]


def test_session_run_requires_auth(server, fsAssetstore):
    """POST session/:id/run senza autenticazione deve restituire 401."""
    resp = server.request(
        path=f"/bids_hive/session/{_MISSING_ID}/run/mriqc",
        method="POST",
    )
    assert resp.status == "401 Unauthorized"


def test_session_run_folder_not_found(server, fsAssetstore, admin_user):
    """POST session/:id/run con folder inesistente deve restituire 400 o 404."""
    resp = server.request(
        path=f"/bids_hive/session/{_MISSING_ID}/run/mriqc",
        method="POST",
        user=admin_user,
    )
    assert resp.status in ("400 Bad Request", "404 Not Found")


def test_session_run_unsupported_tool(server, fsAssetstore, admin_user):
    """toolId non valido su una sessione reale → 400 col messaggio del controllo toolId."""
    ses = _make_session(admin_user, "sub-001")[0]
    resp = server.request(
        path=f"/bids_hive/session/{ses['_id']}/run/invalid_tool",
        method="POST",
        user=admin_user,
    )
    assert resp.status == "400 Bad Request"
    assert "Unsupported tool" in resp.json["message"]


# ── Superficie di lancio a livello item rimossa ───────────────────────────────


@pytest.mark.parametrize("tool", _TOOLS)
def test_item_level_run_route_removed(server, fsAssetstore, admin_user, tool):
    """POST /:itemId/run/:toolId non esiste più (anche per un item reale e admin)."""
    item = _make_item(admin_user)
    resp = server.request(
        path=f"/bids_hive/{item['_id']}/run/{tool}",
        method="POST",
        user=admin_user,
    )
    _assert_no_route(resp)
    # nessun effetto collaterale: nessuno stato scritto sull'item
    from girder.models.item import Item

    assert not (Item().load(item["_id"], force=True).get("diadema") or {}).get(tool)


@pytest.mark.parametrize("tool", _TOOLS)
def test_item_level_run_route_removed_for_anonymous(server, fsAssetstore, tool):
    """Anche da anonimo la route non deve esistere (no route, non 401 di una route viva)."""
    resp = server.request(
        path=f"/bids_hive/{_MISSING_ID}/run/{tool}", method="POST"
    )
    _assert_no_route(resp)


@pytest.mark.parametrize("action", ["cancel", "reset"])
def test_item_level_cancel_reset_routes_removed(server, fsAssetstore, admin_user, action):
    """POST /:itemId/cancel|reset/:toolId esistevano solo per il run item-level."""
    item = _make_item(admin_user)
    resp = server.request(
        path=f"/bids_hive/{item['_id']}/{action}/mriqc",
        method="POST",
        user=admin_user,
    )
    _assert_no_route(resp)


# ── Test REST endpoint /results ───────────────────────────────────────────────


def test_get_results_route_removed(server, fsAssetstore, user):
    """GET /:id/results non esiste più: 'No matching route', non un errore di modelParam."""
    resp = server.request(
        path=f"/bids_hive/{_MISSING_ID}/results", method="GET", user=user
    )
    _assert_no_route(resp)


# ── Test REST settings ────────────────────────────────────────────────────────


def test_settings_requires_admin(server, fsAssetstore, user):
    """GET /settings non-admin deve restituire 403."""
    resp = server.request(
        path="/bids_hive/settings",
        method="GET",
        user=user,
    )
    assert resp.status == "403 Forbidden"


def test_settings_get_defaults(server, fsAssetstore, admin_user):
    """GET /settings admin restituisce i default corretti."""
    resp = server.request(
        path="/bids_hive/settings",
        method="GET",
        user=admin_user,
    )
    assert resp.status == "200 OK"
    body = resp.json
    assert "diadema.output_storage" not in body
    assert "diadema.widget_enabled" in body
    assert body["diadema.widget_enabled"]["mriqc"] is True
    assert body["diadema.widget_enabled"]["lstai"] is True


def test_settings_update_and_read(server, fsAssetstore, admin_user):
    """PUT /settings aggiorna un valore, GET lo ritorna aggiornato."""
    modes = {"dataset": "hidden", "subject": "open", "session": "open", "item": "hidden"}
    resp = server.request(
        path="/bids_hive/settings", method="PUT", user=admin_user, type="application/json",
        body=json.dumps({"diadema.panel_modes": modes}),
    )
    assert resp.status == "200 OK"
    assert resp.json["updated"]["diadema.panel_modes"] == modes
    assert server.request(path="/bids_hive/settings", user=admin_user).json["diadema.panel_modes"] == modes


def test_removed_dir_settings_stored_in_db_are_ignored(server, admin_user):
    """Valori salvati prima della rimozione: nessun errore, non escono e non si possono riscrivere."""
    for key in ("diadema.mriqc_output_dir", "diadema.subjects_dir", "diadema.lstai_output_dir"):
        Setting().collection.insert_one({"key": key, "value": "/old"})
    out = server.request(path="/bids_hive/settings", user=admin_user)
    assert out.status == "200 OK" and "/old" not in out.json.values()
    resp = server.request(path="/bids_hive/settings", method="PUT", user=admin_user, type="application/json",
                          body=json.dumps({"diadema.subjects_dir": "/x"}))
    assert resp.status == "400 Bad Request"


def test_widget_enabled_accepts_tools_from_approved_manifests(server, admin_user):
    Setting().set("diadema.widget_enabled", {"mriqc": True})
    with pytest.raises(ValidationException):
        Setting().set("diadema.widget_enabled", {"mytool": False})
    Setting().collection.insert_one({"key": "diadema.tool_manifests", "value": {"mytool": {}}})
    Setting()._cache = None
    Setting().set("diadema.widget_enabled", {"mytool": False})


@pytest.mark.parametrize("route", ["derivatives_root", "participant_label"])
def test_item_level_routes_are_gone(server, user, route):
    folder = Folder().createFolder(user, "mia", parentType="user", creator=user)
    item = Item().createItem("a.nii.gz", user, folder)
    assert server.request(path=f"/bids_hive/{item['_id']}/{route}", user=user).status == "400 Bad Request"


def test_settings_output_storage_rejected(server, fsAssetstore, admin_user):
    """diadema.output_storage è stata rimossa: la chiave è sconosciuta (400)."""
    resp = server.request(
        path="/bids_hive/settings",
        method="PUT",
        user=admin_user,
        type="application/json",
        body='{"diadema.output_storage": "item"}',
    )
    assert resp.status == "400 Bad Request"


def test_system_setting_output_storage_rejected(server, fsAssetstore, admin_user):
    """PUT /system/setting con la chiave rimossa: Girder risponde 400 (chiave non registrata)."""
    resp = server.request(
        path="/system/setting",
        method="PUT",
        user=admin_user,
        params={"key": "diadema.output_storage", "value": "item"},
    )
    assert resp.status == "400 Bad Request"


def test_settings_unknown_key(server, fsAssetstore, admin_user):
    """PUT /settings con chiave non riconosciuta deve restituire 400."""
    resp = server.request(
        path="/bids_hive/settings",
        method="PUT",
        user=admin_user,
        type="application/json",
        body='{"diadema.unknown_key": "value"}',
    )
    assert resp.status == "400 Bad Request"


# ── Test REST endpoint cleanup_stuck_jobs ─────────────────────────────────────


def test_cleanup_requires_admin(server, fsAssetstore, user):
    """POST /cleanup_stuck_jobs non-admin deve restituire 403."""
    resp = server.request(
        path="/bids_hive/cleanup_stuck_jobs",
        method="POST",
        user=user,
    )
    assert resp.status == "403 Forbidden"


def test_cleanup_dry_run(server, fsAssetstore, admin_user):
    """POST /cleanup_stuck_jobs?dryRun=true deve restituire la lista senza modificare."""
    resp = server.request(
        path="/bids_hive/cleanup_stuck_jobs",
        method="POST",
        user=admin_user,
        params={"dryRun": True},
    )
    assert resp.status == "200 OK"
    body = resp.json
    assert body["dry_run"] is True
    assert "jobs_found" in body
    assert "limit" in body


# ── Helper: crea un item scrivibile per un utente ─────────────────────────────


def _make_item(owner, name="sub-001_T1w.nii.gz"):
    from girder.models.folder import Folder
    from girder.models.item import Item

    folder = Folder().createFolder(
        owner, "DiademaTest", parentType="user", creator=owner, reuseExisting=True
    )
    return Item().createItem(name, owner, folder)


# ── Test validazione input del run di sessione ──────────────────────────────
# (il 409 su run attivo di sessione è coperto in test_batch.py)


def _session_run(server, user, tool, params):
    from girder.models.folder import Folder

    folder = Folder().createFolder(
        user, "ses-01", parentType="user", creator=user, reuseExisting=True
    )
    return server.request(
        path=f"/bids_hive/session/{folder['_id']}/run/{tool}",
        method="POST",
        user=user,
        params=params,
    )


def test_session_run_validation_bad_participant_label(server, fsAssetstore, admin_user):
    """participantLabel non alfanumerico → 400 (prima del dispatch)."""
    resp = _session_run(server, admin_user, "mriqc", {"participantLabel": "bad!!"})
    assert resp.status == "400 Bad Request"


def test_session_run_validation_bad_directive(server, fsAssetstore, admin_user):
    """directive FreeSurfer fuori dai valori del manifest → 400."""
    approve("freesurfer")
    resp = _session_run(server, admin_user, "freesurfer", {"directive": "-evil"})
    assert resp.status == "400 Bad Request"
    assert "directive" in resp.json["message"]


def test_session_run_no_access_is_403(server, fsAssetstore, admin_user, user):
    """Utente senza accesso (né READ) alla folder di un altro → 403 e nessuno stato scritto."""
    from girder.models.folder import Folder

    folder = Folder().createFolder(
        admin_user, "ses-priv", parentType="user", creator=admin_user, public=False
    )
    resp = server.request(
        path=f"/bids_hive/session/{folder['_id']}/run/mriqc",
        method="POST",
        user=user,
    )
    assert resp.status == "403 Forbidden"
    assert not (Folder().load(folder["_id"], force=True).get("diadema") or {}).get("mriqc")


# ── Test ownership force_cancelled ────────────────────────────────────────────


def test_force_cancelled_requires_ownership(server, fsAssetstore, admin_user, user):
    """Un utente non può forzare a CANCELLED il job di un altro utente → 403."""
    from girder_jobs.models.job import Job

    job = Job().createJob(
        title="owned-by-admin", type="diadema_mriqc", user=admin_user, public=False
    )
    resp = server.request(
        path=f"/bids_hive/job/{job['_id']}/force_cancelled",
        method="POST",
        user=user,
    )
    assert resp.status == "403 Forbidden"


# ── Helper: sessione BIDS sintetica con un file reale ─────────────────────────


def _make_session(owner, sub, root_name="BIDSOverride"):
    """Crea root/sub/ses-01/anat/item/file(link) e ritorna (ses_folder, file)."""
    from girder.models.file import File
    from girder.models.folder import Folder
    from girder.models.item import Item

    root = Folder().createFolder(
        owner, root_name, parentType="user", creator=owner, reuseExisting=True
    )
    # radice BIDS vera: senza, i tool pull non hanno dove scrivere i derivati (400 al lancio)
    Item().createItem("dataset_description.json", owner, root, reuseExisting=True)
    sub_f = Folder().createFolder(root, sub, parentType="folder", creator=owner, reuseExisting=True)
    ses = Folder().createFolder(sub_f, "ses-01", parentType="folder", creator=owner, reuseExisting=True)
    anat = Folder().createFolder(ses, "anat", parentType="folder", creator=owner, reuseExisting=True)
    item = Item().createItem(f"{sub}_ses-01_T1w.nii.gz", owner, anat)
    f = File().createLinkFile(item["name"], item, "item", "http://example.invalid/x", owner)
    return ses, f


# ── widget_settings (lettura per utenti normali) ──────────────────────────────

_WIDGET_KEYS = {
    "diadema.widget_enabled",
    "diadema.widget_fields_mriqc",
    "diadema.widget_fields_freesurfer",
    "diadema.panel_modes",
    "can_launch",  # esito per l'utente corrente, mai la lista degli abilitati
}


def test_widget_settings_requires_login(server, fsAssetstore):
    resp = server.request(path="/bids_hive/widget_settings", method="GET")
    assert resp.status == "401 Unauthorized"


def test_widget_settings_normal_user_only_widget_keys(server, fsAssetstore, user):
    resp = server.request(path="/bids_hive/widget_settings", method="GET", user=user)
    assert resp.status == "200 OK"
    assert set(resp.json) == _WIDGET_KEYS  # nessuna dir di output


def test_full_settings_still_admin_only(server, fsAssetstore, user):
    resp = server.request(path="/bids_hive/settings", method="GET", user=user)
    assert resp.status == "403 Forbidden"


# ── PUT /:id/processing/:toolId: permessi ─────────────────────────────────────
# Tool freesurfer: per MRIQC la rotta risponde sempre 403 (stato scritto dal server, test_pull_switch).


def _put_processing(server, item, user=None):
    import json

    return server.request(
        path=f"/bids_hive/{item['_id']}/processing/freesurfer",
        method="PUT",
        user=user,
        type="application/json",
        body=json.dumps({"status": "running"}),
    )


def test_processing_anonymous_401(server, fsAssetstore, admin_user):
    assert _put_processing(server, _leftover_item(admin_user)).status == "401 Unauthorized"


def test_processing_read_only_403_unchanged(server, fsAssetstore, admin_user, user):
    from girder.constants import AccessType
    from girder.models.folder import Folder
    from girder.models.item import Item

    item = _leftover_item(admin_user)
    # gli item ereditano l'ACL dalla folder
    Folder().setUserAccess(Folder().load(item["folderId"], force=True), user, AccessType.READ, save=True)
    resp = _put_processing(server, item, user)
    assert resp.status == "403 Forbidden"
    assert not Item().load(item["_id"], force=True).get("diadema")


def test_processing_owner_write_200(server, fsAssetstore, admin_user):
    from girder.models.item import Item

    item = _leftover_item(admin_user)
    resp = _put_processing(server, item, admin_user)
    assert resp.status == "200 OK"
    assert Item().load(item["_id"], force=True)["diadema"]["freesurfer"]["status"] == "running"


def _leftover_item(owner):
    """PUT processing scrive solo su una sessione con un job Celery rimasto dall'upgrade."""
    from girder.models.folder import Folder
    from girder.models.item import Item

    ses = Folder().createFolder(owner, "ses-01", parentType="user", creator=owner, reuseExisting=True)
    job = Job().createJob(title="t", type="diadema_freesurfer", user=owner, handler="celery_handler")
    Folder().update({"_id": ses["_id"]}, {"$set": {"diadema.freesurfer": {
        "status": "running", "job_id": str(job["_id"])}}})
    return Item().createItem("sub-001_T1w.nii.gz", owner, ses)


# ── Override file id: devono stare nel sottoalbero della sessione ─────────────

_BAD_ID = "not-an-objectid"


@pytest.fixture
def _approved(server):
    approve("freesurfer", "lstai")


def _override_run(server, user, ses, tool, param, value):
    return server.request(
        path=f"/bids_hive/session/{ses['_id']}/run/{tool}",
        method="POST", user=user, params={param: value},
    )


@pytest.mark.parametrize(
    "tool,param",
    [("freesurfer", "t1wFileId"), ("freesurfer", "t2wFileId"),
     ("lstai", "flairFileId"), ("lstai", "t1wFileId"), ("mriqc", "selectedFileIds")],
)
def test_override_file_from_other_session_rejected(
    server, fsAssetstore, admin_user, _approved, tool, param
):
    ses, _ = _make_session(admin_user, "sub-001")
    _, other_file = _make_session(admin_user, "sub-002")  # leggibile, ma altro soggetto
    resp = _override_run(server, admin_user, ses, tool, param, str(other_file["_id"]))
    assert resp.status == "400 Bad Request"
    assert Job().find({}).count() == 0


@pytest.mark.parametrize("tool,param", [("freesurfer", "t1wFileId"), ("mriqc", "selectedFileIds")])
def test_override_file_malformed_id_rejected(
    server, fsAssetstore, admin_user, _approved, tool, param
):
    ses, _ = _make_session(admin_user, "sub-001")
    resp = _override_run(server, admin_user, ses, tool, param, _BAD_ID)
    assert resp.status == "400 Bad Request"
    assert Job().find({}).count() == 0


@pytest.mark.parametrize("tool,param", [("freesurfer", "t1wFileId"), ("mriqc", "selectedFileIds")])
def test_override_file_in_session_accepted(
    server, fsAssetstore, admin_user, _approved, tool, param
):
    ses, f = _make_session(admin_user, "sub-001")
    resp = _override_run(server, admin_user, ses, tool, param, str(f["_id"]))
    assert resp.status == "200 OK", resp.json
    job = Job().load(resp.json["job_id"], force=True)
    assert job["handler"] == "diadema_pull"
    kwargs = job["kwargs"] if isinstance(job["kwargs"], dict) else json.loads(job["kwargs"])
    assert [i["file_id"] for i in kwargs["inputs"]] == [str(f["_id"])]


def test_keep_subjects_dir_default_false(server):
    resp = server.request(path="/describe", isJson=True)
    params = [
        p
        for methods in resp.json["paths"].values()
        for op in methods.values()
        for p in op.get("parameters", [])
        if p.get("name") == "keepSubjectsDir"
    ]
    assert params, "keepSubjectsDir non dichiarato"
    assert all(p.get("default") is False for p in params)
