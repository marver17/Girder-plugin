"""
Test di base per DIADEMA Pipeline
──────────────────────────────────────────────────────────────────────────────
Usa pytest-girder per creare un server Girder in-process.

Esecuzione:
    pytest diadema_pipeline/plugin_tests/ -v
──────────────────────────────────────────────────────────────────────────────
"""

import pytest

pytestmark = pytest.mark.plugin("diadema_pipeline")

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
    """Verifica che il plugin diadema_pipeline si carichi e risponda sulla route corretta."""
    resp = server.request(path="/diadema_pipeline/settings", method="GET")
    # 401 = autenticazione richiesta → plugin caricato (non 404)
    assert resp.status != "404 Not Found", "Il plugin diadema_pipeline non è caricato"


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
        path=f"/diadema_pipeline/session/{_MISSING_ID}/run/mriqc",
        method="POST",
    )
    assert resp.status == "401 Unauthorized"


def test_session_run_folder_not_found(server, fsAssetstore, admin_user):
    """POST session/:id/run con folder inesistente deve restituire 400 o 404."""
    resp = server.request(
        path=f"/diadema_pipeline/session/{_MISSING_ID}/run/mriqc",
        method="POST",
        user=admin_user,
    )
    assert resp.status in ("400 Bad Request", "404 Not Found")


def test_session_run_unsupported_tool(server, fsAssetstore, admin_user):
    """toolId non valido su una sessione reale → 400 col messaggio del controllo toolId."""
    ses = _make_session(admin_user, "sub-001")[0]
    resp = server.request(
        path=f"/diadema_pipeline/session/{ses['_id']}/run/invalid_tool",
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
        path=f"/diadema_pipeline/{item['_id']}/run/{tool}",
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
        path=f"/diadema_pipeline/{_MISSING_ID}/run/{tool}", method="POST"
    )
    _assert_no_route(resp)


@pytest.mark.parametrize("action", ["cancel", "reset"])
def test_item_level_cancel_reset_routes_removed(server, fsAssetstore, admin_user, action):
    """POST /:itemId/cancel|reset/:toolId esistevano solo per il run item-level."""
    item = _make_item(admin_user)
    resp = server.request(
        path=f"/diadema_pipeline/{item['_id']}/{action}/mriqc",
        method="POST",
        user=admin_user,
    )
    _assert_no_route(resp)


# ── Test REST endpoint /results ───────────────────────────────────────────────


def test_get_results_route_removed(server, fsAssetstore, user):
    """GET /:id/results non esiste più: 'No matching route', non un errore di modelParam."""
    resp = server.request(
        path=f"/diadema_pipeline/{_MISSING_ID}/results", method="GET", user=user
    )
    _assert_no_route(resp)


# ── Test REST settings ────────────────────────────────────────────────────────


def test_settings_requires_admin(server, fsAssetstore, user):
    """GET /settings non-admin deve restituire 403."""
    resp = server.request(
        path="/diadema_pipeline/settings",
        method="GET",
        user=user,
    )
    assert resp.status == "403 Forbidden"


def test_settings_get_defaults(server, fsAssetstore, admin_user):
    """GET /settings admin restituisce i default corretti."""
    resp = server.request(
        path="/diadema_pipeline/settings",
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
    resp = server.request(
        path="/diadema_pipeline/settings",
        method="PUT",
        user=admin_user,
        type="application/json",
        body='{"diadema.mriqc_output_dir": "/tmp/mriqc-out"}',
    )
    assert resp.status == "200 OK"
    assert resp.json["updated"]["diadema.mriqc_output_dir"] == "/tmp/mriqc-out"

    resp2 = server.request(
        path="/diadema_pipeline/settings",
        method="GET",
        user=admin_user,
    )
    assert resp2.json["diadema.mriqc_output_dir"] == "/tmp/mriqc-out"


def test_settings_output_storage_rejected(server, fsAssetstore, admin_user):
    """diadema.output_storage è stata rimossa: la chiave è sconosciuta (400)."""
    resp = server.request(
        path="/diadema_pipeline/settings",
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
        path="/diadema_pipeline/settings",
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
        path="/diadema_pipeline/cleanup_stuck_jobs",
        method="POST",
        user=user,
    )
    assert resp.status == "403 Forbidden"


def test_cleanup_dry_run(server, fsAssetstore, admin_user):
    """POST /cleanup_stuck_jobs?dryRun=true deve restituire la lista senza modificare."""
    resp = server.request(
        path="/diadema_pipeline/cleanup_stuck_jobs",
        method="POST",
        user=admin_user,
        params={"dryRun": True},
    )
    assert resp.status == "200 OK"
    body = resp.json
    assert body["dry_run"] is True
    assert "jobs_found" in body
    assert "limit" in body


# ── Test task (mock) ──────────────────────────────────────────────────────────


def test_task_mriqc_skips_if_job_terminal(monkeypatch):
    """
    run_mriqc_task deve uscire subito se il job è già in stato terminale.
    Usa monkeypatch per simulare GirderClient senza un server reale.
    """
    from girder_diadema_pipeline.tasks import run_mriqc_task

    class _FakeTask:
        class request:
            girder_client_token = "fake_token"
            girder_api_url = "http://girder:8080/api/v1"

    class _FakeGC:
        def __init__(self, **kwargs):
            pass

        token = None

        def get(self, path):
            # Simula job già in SUCCESS (status=3)
            return {"status": 3}

    # idempotency_guard fa `from girder_client import GirderClient` localmente:
    # va quindi patchato l'attributo sul modulo girder_client.
    monkeypatch.setattr("girder_client.GirderClient", _FakeGC)

    result = run_mriqc_task.run.__func__(
        _FakeTask(),
        item_id="fake_item",
        file_id="fake_file",
        file_name="test.nii",
        job_id="fake_job",
        job_token_id="fake_token",
    )

    assert result["status"] == "skipped"


def test_task_freesurfer_skips_if_job_terminal(monkeypatch):
    """
    run_freesurfer_task deve uscire subito se il job è già in stato terminale.
    """
    from girder_diadema_pipeline.tasks import run_freesurfer_task

    class _FakeTask:
        class request:
            girder_client_token = "fake_token"
            girder_api_url = "http://girder:8080/api/v1"

    class _FakeGC:
        def __init__(self, **kwargs):
            pass

        token = None

        def get(self, path):
            return {"status": 5}  # CANCELLED

    monkeypatch.setattr("girder_client.GirderClient", _FakeGC)

    result = run_freesurfer_task.run.__func__(
        _FakeTask(),
        item_id="fake_item",
        file_id="fake_file",
        file_name="test.nii",
        job_id="fake_job",
        job_token_id="fake_token",
    )

    assert result["status"] == "skipped"


def test_task_lstai_skips_if_job_terminal(monkeypatch):
    """
    run_lstai_task (ora implementato) deve uscire subito con status 'skipped'
    se il job è già in stato terminale, senza eseguire lst_ai.
    """
    from girder_diadema_pipeline.tasks import run_lstai_task

    class _FakeTask:
        class request:
            girder_client_token = "fake_token"
            girder_api_url = "http://girder:8080/api/v1"

    class _FakeGC:
        def __init__(self, **kwargs):
            pass

        token = None

        def get(self, path):
            return {"status": 5}  # CANCELLED (terminale)

    monkeypatch.setattr("girder_client.GirderClient", _FakeGC)

    result = run_lstai_task.run.__func__(
        _FakeTask(),
        item_id="fake_item",
        file_id="fake_file",
        file_name="test.nii",
        job_id="fake_job",
        job_token_id="fake_token",
    )

    assert result["status"] == "skipped"


# ── Test parser FreeSurfer ────────────────────────────────────────────────────


def test_parse_aseg_stats_basic():
    """Verifica che _parse_aseg_stats legga correttamente volumi subcorticali."""
    import tempfile
    from pathlib import Path

    from girder_diadema_pipeline.tasks.freesurfer import _parse_aseg_stats

    # Formato reale aseg.stats (colonne: Index SegId NVoxels Volume_mm3 StructName ...)
    fake_content = """\
# Header
# Measure BrainSeg, BrainSegVol, Brain Segmentation Volume, 1234567.0, mm^3
  0  2  5000  4200.5  Left-Cerebral-White-Matter  80.0  10.0  5.0  200.0  195.0
  1 17  3500  2900.0  Left-Hippocampus             70.0   9.5  4.5  180.0  175.5
  2 53  3200  2600.0  Right-Hippocampus            68.0   8.5  3.5  170.0  166.5
"""
    with tempfile.NamedTemporaryFile(suffix=".stats", delete=False, mode="w") as f:
        f.write(fake_content)
        path = Path(f.name)
    try:
        result = _parse_aseg_stats(path)
        assert "Left-Hippocampus" in result
        assert abs(result["Left-Hippocampus"] - 2900.0) < 0.01
        assert "Right-Hippocampus" in result
        assert abs(result["Right-Hippocampus"] - 2600.0) < 0.01
    finally:
        path.unlink(missing_ok=True)


def test_parse_global_measures_basic():
    """Verifica che _parse_global_measures estragga le misure globali."""
    import tempfile
    from pathlib import Path

    from girder_diadema_pipeline.tasks.freesurfer import _parse_global_measures

    fake_content = """\
# Measure BrainSeg, BrainSegVol, Brain Segmentation Volume, 1234567.0, mm^3
# Measure eTIV, EstimatedTotalIntraCranialVol, Estimated Total Intracranial Volume, 1500000.0, mm^3
  0  2  5000  4200.5  Left-Cerebral-White-Matter  80.0  10.0  5.0  200.0  195.0
"""
    with tempfile.NamedTemporaryFile(suffix=".stats", delete=False, mode="w") as f:
        f.write(fake_content)
        path = Path(f.name)
    try:
        result = _parse_global_measures(path)
        assert "BrainSeg" in result
        assert abs(result["BrainSeg"] - 1234567.0) < 1.0
        assert "eTIV" in result
    finally:
        path.unlink(missing_ok=True)


def test_parse_aparc_stats_basic():
    """Verifica che _parse_aparc_stats legga la parcellazione corticale."""
    import tempfile
    from pathlib import Path

    from girder_diadema_pipeline.tasks.freesurfer import _parse_aparc_stats

    fake_content = """\
# Header
bankssts  1234  890  2340  2.67  0.45  0.12  0.09  12  2
caudalanteriorcingulate  456  310  890  2.10  0.38  0.11  0.08  8  1
"""
    with tempfile.NamedTemporaryFile(suffix=".stats", delete=False, mode="w") as f:
        f.write(fake_content)
        path = Path(f.name)
    try:
        result = _parse_aparc_stats(path)
        assert "bankssts" in result
        assert result["bankssts"]["GrayVol"] == 2340
        assert abs(result["bankssts"]["ThickAvg"] - 2.67) < 0.001
    finally:
        path.unlink(missing_ok=True)


# ── Test backstop time-limit Celery ───────────────────────────────────────────


def test_tool_soft_time_limit_helper():
    """_tool_soft_time_limit ricava il soft limit dal timeout del tool."""
    from girder_diadema_pipeline.rest import _tool_soft_time_limit

    assert _tool_soft_time_limit("mriqc", {"timeout": 1800}) == 1800
    assert _tool_soft_time_limit("freesurfer", {"timeout": 14400}) == 14400
    # LST-AI non passa un timeout esplicito → default del task
    assert _tool_soft_time_limit("lstai", {}) == 3600
    # Valori non numerici o non positivi → nessun limite imposto
    assert _tool_soft_time_limit("mriqc", {"timeout": "abc"}) is None
    assert _tool_soft_time_limit("mriqc", {"timeout": 0}) is None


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
        path=f"/diadema_pipeline/session/{folder['_id']}/run/{tool}",
        method="POST",
        user=user,
        params=params,
    )


def test_session_run_validation_bad_participant_label(server, fsAssetstore, admin_user):
    """participantLabel non alfanumerico → 400 (prima del dispatch)."""
    resp = _session_run(server, admin_user, "mriqc", {"participantLabel": "bad!!"})
    assert resp.status == "400 Bad Request"


def test_session_run_validation_bad_directive(server, fsAssetstore, admin_user):
    """directive FreeSurfer fuori whitelist → 400."""
    resp = _session_run(server, admin_user, "freesurfer", {"directive": "-evil"})
    assert resp.status == "400 Bad Request"


def test_session_extra_flags_requires_admin(server, fsAssetstore, user):
    """extraFlags da utente non-admin → 403."""
    resp = _session_run(server, user, "freesurfer", {"extraFlags": "-foo"})
    assert resp.status == "403 Forbidden"


def test_session_run_no_access_is_403(server, fsAssetstore, admin_user, user):
    """Utente senza accesso (né READ) alla folder di un altro → 403 e nessuno stato scritto."""
    from girder.models.folder import Folder

    folder = Folder().createFolder(
        admin_user, "ses-priv", parentType="user", creator=admin_user, public=False
    )
    resp = server.request(
        path=f"/diadema_pipeline/session/{folder['_id']}/run/mriqc",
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
        path=f"/diadema_pipeline/job/{job['_id']}/force_cancelled",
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
    resp = server.request(path="/diadema_pipeline/widget_settings", method="GET")
    assert resp.status == "401 Unauthorized"


def test_widget_settings_normal_user_only_widget_keys(server, fsAssetstore, user):
    resp = server.request(path="/diadema_pipeline/widget_settings", method="GET", user=user)
    assert resp.status == "200 OK"
    assert set(resp.json) == _WIDGET_KEYS  # nessuna dir di output


def test_full_settings_still_admin_only(server, fsAssetstore, user):
    resp = server.request(path="/diadema_pipeline/settings", method="GET", user=user)
    assert resp.status == "403 Forbidden"


# ── PUT /:id/processing/:toolId: permessi ─────────────────────────────────────
# Tool freesurfer: per MRIQC la rotta risponde sempre 403 (stato scritto dal server, test_pull_switch).


def _put_processing(server, item, user=None):
    import json

    return server.request(
        path=f"/diadema_pipeline/{item['_id']}/processing/freesurfer",
        method="PUT",
        user=user,
        params={"data": json.dumps({"status": "running"})},
    )


def test_processing_anonymous_401(server, fsAssetstore, admin_user):
    assert _put_processing(server, _make_item(admin_user)).status == "401 Unauthorized"


def test_processing_read_only_403_unchanged(server, fsAssetstore, admin_user, user):
    from girder.constants import AccessType
    from girder.models.folder import Folder
    from girder.models.item import Item

    item = _make_item(admin_user)
    # gli item ereditano l'ACL dalla folder
    Folder().setUserAccess(Folder().load(item["folderId"], force=True), user, AccessType.READ, save=True)
    resp = _put_processing(server, item, user)
    assert resp.status == "403 Forbidden"
    assert not Item().load(item["_id"], force=True).get("diadema")


def test_processing_owner_write_200(server, fsAssetstore, admin_user):
    from girder.models.item import Item

    item = _make_item(admin_user)
    resp = _put_processing(server, item, admin_user)
    assert resp.status == "200 OK"
    assert Item().load(item["_id"], force=True)["diadema"]["freesurfer"]["status"] == "running"


# ── Override file id: devono stare nel sottoalbero della sessione ─────────────

_BAD_ID = "not-an-objectid"


@pytest.fixture
def _no_dispatch(monkeypatch):
    calls = []

    class _R:
        id = "fake"

    def _fake(*a, **kw):
        calls.append(kw)
        return _R()

    from girder_diadema_pipeline import tasks

    for n in ("run_mriqc_task", "run_freesurfer_task", "run_lstai_task"):
        monkeypatch.setattr(getattr(tasks, n), "apply_async", _fake)
    return calls


def _override_run(server, user, ses, tool, param, value):
    return server.request(
        path=f"/diadema_pipeline/session/{ses['_id']}/run/{tool}",
        method="POST", user=user, params={param: value},
    )


@pytest.mark.parametrize(
    "tool,param",
    [("freesurfer", "t1wFileId"), ("freesurfer", "t2wFileId"),
     ("lstai", "flairFileId"), ("lstai", "t1wFileId"), ("mriqc", "selectedFileIds")],
)
def test_override_file_from_other_session_rejected(
    server, fsAssetstore, admin_user, _no_dispatch, tool, param
):
    ses, _ = _make_session(admin_user, "sub-001")
    _, other_file = _make_session(admin_user, "sub-002")  # leggibile, ma altro soggetto
    resp = _override_run(server, admin_user, ses, tool, param, str(other_file["_id"]))
    assert resp.status == "400 Bad Request"
    assert _no_dispatch == []


@pytest.mark.parametrize("tool,param", [("freesurfer", "t1wFileId"), ("mriqc", "selectedFileIds")])
def test_override_file_malformed_id_rejected(
    server, fsAssetstore, admin_user, _no_dispatch, tool, param
):
    ses, _ = _make_session(admin_user, "sub-001")
    resp = _override_run(server, admin_user, ses, tool, param, _BAD_ID)
    assert resp.status == "400 Bad Request"
    assert _no_dispatch == []


@pytest.mark.parametrize("tool,param", [("freesurfer", "t1wFileId"), ("mriqc", "selectedFileIds")])
def test_override_file_in_session_accepted(
    server, fsAssetstore, admin_user, _no_dispatch, tool, param
):
    from girder_jobs.models.job import Job

    ses, f = _make_session(admin_user, "sub-001")
    resp = _override_run(server, admin_user, ses, tool, param, str(f["_id"]))
    assert resp.status == "200 OK", resp.json
    if tool == "mriqc":
        # MRIQC e' un job pull: niente Celery, il file selezionato diventa l'input
        assert _no_dispatch == []
        job = Job().load(resp.json["job_id"], force=True)
        assert job["handler"] == "diadema_pull"
        assert [i["file_id"] for i in job["kwargs"]["inputs"]] == [str(f["_id"])]
    else:
        assert len(_no_dispatch) == 1
