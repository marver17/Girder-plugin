"""
Test di igiene dei task (pacchetto F0.b). Descrivono il comportamento CORRETTO:
  1. un upload derivato fallito propaga l'errore (niente None silenzioso);
  2. il percorso dei derivati include ses-<label>;
  3. gli errori salvati in diadema.<tool>.error non contengono stderr/percorsi/nomi file;
  4. keepSubjectsDir ha default False;
  5. MRIQC e LST-AI lavorano in una cartella temporanea per job, sempre rimossa.
Solo dati sintetici; i task girano con GirderClient e subprocess finti (nessun worker).
"""

import io
import gzip
import os
from pathlib import Path

import nibabel as nib
import numpy as np
import pytest

pytestmark = pytest.mark.plugin("diadema_pipeline")

from girder_diadema_pipeline.tasks import _helpers, freesurfer, lstai, mriqc

# Marcatori che NON devono comparire nei messaggi di errore salvati.
STDERR = "Traceback /data/secret/SYNTHPAZIENTEX_T1w.nii.gz ValueError boom"
LEAKS = ("Traceback", "/data/secret", "SYNTHPAZIENTEX", "boom")


# ── 1-2: bids_upload_derivative ──────────────────────────────────────────────


class FakeGC:
    """GirderClient minimale: registra le cartelle create come path."""

    def __init__(self, fail_upload=False):
        self.folders = {}  # (parentId, name) -> id
        self.paths = {}  # id -> path
        self.fail_upload = fail_upload
        self.uploads = []

    def get(self, path, parameters=None, **kw):
        if path == "folder":
            fid = self.folders.get((parameters["parentId"], parameters["name"]))
            return [{"_id": fid}] if fid else []
        if path == "item":
            return []
        return {}

    def post(self, path, parameters=None, **kw):
        new_id = f"id{len(self.paths) + 1}"
        if path == "folder":
            parent = parameters["parentId"]
            self.folders[(parent, parameters["name"])] = new_id
            self.paths[new_id] = self.paths.get(parent, "ROOT") + "/" + parameters["name"]
        else:
            self.paths[new_id] = self.paths.get(parameters["folderId"]) + "/" + parameters["name"]
        return {"_id": new_id}

    def uploadFileToItem(self, item_id, path):
        if self.fail_upload:
            raise IOError("upload rifiutato")
        self.uploads.append(self.paths[item_id])


def _upload(gc, tmp_path, **extra):
    f = tmp_path / "sub-01_T1w.json"
    f.write_text("{}")
    return _helpers.bids_upload_derivative(
        gc, None, f, "anat", "01",
        derivatives_root_id="ROOT", derivatives_root_type="folder",
        pipeline_name="mriqc", **extra,
    )


def test_upload_fallito_propaga_errore(tmp_path):
    with pytest.raises(IOError, match="upload rifiutato"):
        _upload(FakeGC(fail_upload=True), tmp_path)


def test_errore_di_rete_su_sessione_non_diventa_none():
    class Down:
        def get(self, *a, **k):
            raise ConnectionError("rete")

    with pytest.raises(ConnectionError):
        _helpers.bids_resolve_session_label(Down(), "f" * 24)


def test_percorso_derivato_include_sessione(tmp_path):
    gc = FakeGC()
    _upload(gc, tmp_path, session_label="01")
    assert gc.uploads == ["ROOT/derivatives/mriqc/sub-01/ses-01/anat/sub-01_T1w.json"]


def test_due_sessioni_stesso_soggetto_non_collidono(tmp_path):
    gc = FakeGC()
    _upload(gc, tmp_path, session_label="01")
    _upload(gc, tmp_path, session_label="02")
    assert len(set(gc.uploads)) == 2


# ── 3 e 5: task con GirderClient e subprocess finti ──────────────────────────


def _nifti_bytes():
    buf = io.BytesIO()
    fh = nib.FileHolder(fileobj=buf)
    nib.Nifti1Image(np.zeros((4, 4, 12), dtype=np.float32), np.eye(4)).to_file_map({"image": fh})
    return gzip.compress(buf.getvalue())


class FakeClient:
    def __init__(self, *a, **kw):
        self.token = None

    def get(self, path, **kw):
        return {"name": "SYNTHPAZIENTEX_T1w.nii.gz", "status": 2, "folderId": "f"}

    def downloadFile(self, file_id, dest):
        Path(dest).write_bytes(_nifti_bytes())


class FakeTask:
    class request:
        girder_api_url = "http://girder/api/v1"
        girder_client_token = "tok"

    class job_manager:
        @staticmethod
        def write(*a, **k):
            pass

        @staticmethod
        def updateProgress(*a, **k):
            pass


class FakePopen:
    """Processo che fallisce subito con exit 1 e stderr sensibile."""

    created = []

    def __init__(self, cmd, *a, **kw):
        FakePopen.created.append(cmd)
        self.returncode = 1
        self.pid = 1
        self.stdout = iter([STDERR + "\n"])
        FakePopen.on_start(cmd)

    on_start = staticmethod(lambda cmd: None)

    def poll(self):
        return 1

    def communicate(self):
        return "", STDERR

    def wait(self, *a, **k):
        return 1


@pytest.fixture
def harness(monkeypatch, tmp_path):
    """Rende eseguibile un task senza rete: ritorna (esegui, errori_salvati)."""
    import girder_client

    monkeypatch.setenv("DIADEMA_DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(girder_client, "GirderClient", FakeClient)
    monkeypatch.setattr(FakePopen, "created", [])
    monkeypatch.setattr(FakePopen, "on_start", staticmethod(lambda cmd: None))
    saved = []

    def rec(gc, _id, tool, **data):
        if data.get("status") == "error":
            saved.append(data["error"]["message"])

    for mod in (mriqc, lstai, freesurfer):
        monkeypatch.setattr(mod, "resolve_girder_url", lambda t: "http://girder/api/v1")
        monkeypatch.setattr(mod, "idempotency_guard", lambda *a: False)
        monkeypatch.setattr(mod, "set_running", lambda *a: None)
        monkeypatch.setattr(mod, "bids_resolve_participant_label", lambda *a: "01")
        monkeypatch.setattr(mod, "bids_resolve_session_label", lambda *a: None)
        monkeypatch.setattr(mod, "update_diadema_tool", rec)
        monkeypatch.setattr(mod.subprocess, "Popen", FakePopen)

    def run(task_fn, **kw):
        with pytest.raises(Exception):
            task_fn.run(item_id="a" * 24, file_id="b" * 24, job_id=None, **kw)
        return saved

    return run, tmp_path


def _assert_no_leak(saved):
    assert FakePopen.created, "il tool non e' partito"
    assert saved, "nessun errore salvato in diadema.<tool>.error"
    assert any("exit 1" in m for m in saved), saved
    for msg in saved:
        for leak in LEAKS:
            assert leak not in msg, f"messaggio salvato espone dati: {msg!r}"


def test_errore_mriqc_senza_stderr(harness):
    run, tmp = harness
    _assert_no_leak(run(mriqc.run_mriqc_task, output_base_dir=str(tmp / "o")))


def test_errore_lstai_senza_stderr(harness):
    run, tmp = harness
    _assert_no_leak(run(lstai.run_lstai_task, output_base_dir=str(tmp / "o")))


def test_errore_freesurfer_senza_log_recon_all(harness):
    run, tmp = harness

    def scrivi_log(cmd):
        log = tmp / "fs" / cmd[cmd.index("-subject") + 1] / "scripts" / "recon-all.log"
        log.parent.mkdir(parents=True)
        log.write_text(STDERR)

    FakePopen.on_start = staticmethod(scrivi_log)
    _assert_no_leak(run(freesurfer.run_freesurfer_task, subjects_dir=str(tmp / "fs")))


@pytest.mark.skip(reason="F1.c/F1.d: cartella per job da ctx.tmpdir, audit punto 10")
@pytest.mark.parametrize("task,flag", [(mriqc.run_mriqc_task, "mriqc"), (lstai.run_lstai_task, "lstai")])
def test_output_in_cartella_temporanea_rimossa(harness, task, flag):
    run, tmp = harness
    persistente = tmp / "persistente"
    seen = []
    FakePopen.on_start = staticmethod(
        lambda cmd: seen.append(Path(cmd[cmd.index("--output") + 1] if flag == "lstai" else cmd[2]))
    )
    run(task, output_base_dir=str(persistente))
    assert seen, "il tool non e' stato avviato"
    # nessuna directory persistente creata, e l'output del job non sopravvive
    assert not persistente.exists()
    assert not seen[0].exists()


# ── 4: default keepSubjectsDir ───────────────────────────────────────────────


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
