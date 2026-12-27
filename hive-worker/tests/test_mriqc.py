"""
Test F1.c2: task MRIQC del worker pull (`hive_worker.mriqc`). Descrivono il comportamento
CORRETTO (design F1.c, sez. 5 e 7 "F1.c2"); finche' il modulo non esiste falliscono uno per uno
(il modulo e' importato dentro la fixture `mq`, non a livello di file).

Numerazione = elenco "F1.c2" della sezione 7 del design:
    1 registrazione in TASKS            2 nessuna dipendenza server        3 successo end to end
    4 gzip degli input non compressi    5 exit != 0                        6 download fallito
    7 timeout                           8 cancellazione durante il poll    9 results 409 / derivative 401
    10 progressMessage senza dati       11 pulizia e nessuna scrittura fuori   12 mai /processing/
    13 inputs vuoto                     14 F1.b invariati (test_worker.py + test_context_results.py)

CONTRATTO ASSUNTO (dove il design non basta)
    * Il modulo usa `subprocess.Popen` (non `from subprocess import Popen`) e `os.killpg`/`os.getpgid`
      tramite `kill_proc`; `POLL_SECONDS` e `tool_version` sono attributi del modulo.
    * Layout: `<tmpdir>/input`, `<tmpdir>/output`, `<tmpdir>/work` (argomento di `-w`).
    * Il MRIQC reale non parte mai: Popen e' sostituito da un finto che scrive JSON (con NaN) e
      HTML sintetici nella cartella di output.
Solo dati sintetici.
"""

import gzip
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import ERROR, SUCCESS, JOB_TOKEN

I_T1, I_BOLD = "c3" * 12, "d4" * 12
F_T1, F_BOLD = "a1" * 12, "b2" * 12
NII_GZ = gzip.compress(b"NIFTI-SINTETICO-T1")
NII_RAW = b"NIFTI-SINTETICO-BOLD-NON-COMPRESSO"
SECRET_STDERR = "TRACEBACK-SINTETICO-segreto-xyz"
INPUTS = [
    {"item_id": I_T1, "file_id": F_T1, "modality": "T1w", "datatype": "anat"},
    {"item_id": I_BOLD, "file_id": F_BOLD, "modality": "bold", "datatype": "func"},
]
ROOT = Path(__file__).resolve().parents[1]


class FakeProc:
    """Finto `subprocess.Popen`: scrive l'output di MRIQC all'avvio e simula poll/terminazione."""

    def __init__(self, world, cmd, **kw):
        self.env, self.cmd, self.kw = world, list(cmd), kw
        self.pid, self.returncode, self.polls, self.killed = 4242, None, 0, False
        env = world
        env.procs.append(self)
        inp = Path(cmd[1])
        for p in sorted(inp.rglob("*")):
            if p.is_file():
                env.layout[p.relative_to(inp).as_posix()] = p.read_bytes()
        if env.exit_code == 0 and not env.hang:
            self._write_output(inp, Path(cmd[2]))
        out = kw.get("stdout")
        if hasattr(out, "write"):  # output del tool su file (F1.g)
            out.write(f"mriqc sintetico avviato\x1b[0m\n{env.stderr}".encode())

    @staticmethod
    def _write_output(inp, out):
        """Come MRIQC: per ogni input `<stem>.nii.gz` scrive `sub-*/ses-*/<dt>/<stem>.json` e `<stem>.html`."""
        metrics_by_mod = {"T1w": {"snr": 12.5, "cjv": float("nan")},
                          "bold": {"fd_mean": 0.25, "tsnr": float("inf")}}
        for nii in sorted(inp.rglob("*.nii.gz")):
            stem, rel = nii.name[:-len(".nii.gz")], nii.parent.relative_to(inp)
            d = out / rel
            d.mkdir(parents=True, exist_ok=True)
            metrics = metrics_by_mod.get(stem.rsplit("_", 1)[1], {"snr": 1.0})
            (d / f"{stem}.json").write_text(json.dumps(metrics))  # scrive NaN/Infinity come MRIQC
            # come MRIQC: figure in file separati, richiamate con percorsi relativi
            fig = out / "sub-001" / "figures" / f"{stem}_desc-zoomed.svg"
            fig.parent.mkdir(parents=True, exist_ok=True)
            fig.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
            (out / f"{stem}.html").write_text(
                f'<html>report sintetico {stem}<img src="./sub-001/figures/{fig.name}">'
                f'<a href="./sub-001/figures/{fig.name}">x</a><object data="../../etc/passwd.svg"></object>'
                f'<img src="./sub-001/figures/missing.svg"><a href="#About">a</a></html>')

    def poll(self):
        self.polls += 1
        if self.env.on_poll:
            self.env.on_poll(self)
        if self.killed:
            return self.returncode
        if self.env.hang or self.polls <= self.env.polls_before_exit:
            return None
        self.returncode = self.env.exit_code
        return self.returncode

    def communicate(self, timeout=None):
        return "", self.env.stderr

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed, self.returncode = True, -9


class MriqcEnv:
    def __init__(self):
        self.procs, self.layout, self.killpg_calls = [], {}, []
        self.exit_code, self.stderr, self.hang = 0, "", False
        self.polls_before_exit, self.on_poll = 2, None

    @property
    def cmd(self):
        return self.procs[0].cmd

    @property
    def tmpdir(self):
        return Path(self.cmd[1]).parent


@pytest.fixture(params=["python", "generic"])
def mq(registry, monkeypatch, request):
    """Ogni test gira due volte: `mriqc.py` e runner generico col manifest `mriqc.yaml` (parita')."""
    import hive_worker.mriqc as legacy
    import hive_worker.runner as runner

    if request.param == "python":
        mod, registry["mriqc"] = legacy, legacy.run  # registro isolato; quella vera e' nel test 1
    else:
        mod, m = runner, runner.MANIFESTS["mriqc"]
        # manifest approvato: Girder mette l'impronta nei kwargs alla consegna
        registry["mriqc"] = lambda ctx, p: runner.run_manifest(ctx, {**p, "manifest_digest": runner.digest(m)}, m)
    env = MriqcEnv()
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: FakeProc(env, cmd, **kw))
    monkeypatch.setattr(os, "getpgid", lambda pid: 999)

    def killpg(pgid, sig):
        env.killpg_calls.append((pgid, sig))
        for p in env.procs:
            p.killed, p.returncode = True, -15

    monkeypatch.setattr(os, "killpg", killpg)
    monkeypatch.setattr(mod, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(mod, "tool_version", lambda name: "0.0.0-sintetico")
    return env, mod


def _add(girder, jid="j1", inputs=INPUTS, **over):
    girder.files.update({F_T1: NII_GZ, F_BOLD: NII_RAW})
    kw = {"participant_label": "001", "session_label": "01", "timeout": 60, "inputs": inputs,
          "embed_report_figures": True, **over}
    girder.add_job(jid, "mriqc", caps=["mriqc"], **kw)


def _find(obj, key):
    """Tutti i valori della chiave `key` in un JSON annidato."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                out.append(v)
            out += _find(v, key)
    elif isinstance(obj, list):
        for v in obj:
            out += _find(v, key)
    return out


# ── 1-2 import ───────────────────────────────────────────────────────────────


def _py(code):
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)


def test_01_import_registra_mriqc_in_tasks():
    r = _py("import hive_worker, hive_worker.mriqc;"
            "assert callable(hive_worker.TASKS['mriqc'])")
    assert r.returncode == 0, r.stderr[-500:]
    # anche l'avvio con `python -m hive_worker` deve registrare il tool
    r = _py("import hive_worker, hive_worker.__main__;"
            "assert 'mriqc' in hive_worker.TASKS")
    assert r.returncode == 0, r.stderr[-500:]


def test_02_nessuna_dipendenza_dal_server():
    r = _py("import sys, hive_worker.mriqc;"
            "bad=[m for m in ('girder','girder_jobs','girder_worker','celery','girder_bids_hive')"
            " if m in sys.modules or any(k.startswith(m+'.') for k in sys.modules)];"
            "assert not bad, bad")
    assert r.returncode == 0, r.stderr[-500:]


# ── 3 successo ───────────────────────────────────────────────────────────────


def test_03_successo_end_to_end(girder, run_worker, mq):
    env, _ = mq
    _add(girder)
    assert run_worker("--max-tasks", "1") == 0
    # download col token DATI
    assert {d["id"] for d in girder.downloads} == {F_T1, F_BOLD}
    assert {d["token"] for d in girder.downloads} == {f"{JOB_TOKEN}-j1"}
    # layout BIDS visto dal comando: dataset_description.json serve a MRIQC per riconoscere il dataset
    assert set(env.layout) == {"dataset_description.json",
                               "sub-001/ses-01/anat/sub-001_ses-01_T1w.nii.gz",
                               "sub-001/ses-01/func/sub-001_ses-01_task-rest_bold.nii.gz"}
    cmd = env.cmd
    assert cmd[0] == "mriqc" and cmd[3] == "participant"
    assert cmd[cmd.index("--participant-label") + 1] == "001"
    assert "--no-sub" in cmd and "--notrack" in cmd and "--verbose-reports" in cmd
    work = Path(cmd[cmd.index("-w") + 1])
    assert (Path(cmd[1]).name, Path(cmd[2]).name, work.name) == ("input", "output", "work")
    assert Path(cmd[1]).parent == Path(cmd[2]).parent == work.parent
    # upload coi JOB token e datatype giusto
    got = {(d["name"], d["datatype"]) for d in girder.derivatives}
    # layout BIDS-Derivatives: metriche in sub-/ses-/<dt>/, report alla radice, log in logs/ (.bidsignore)
    assert got == {("sub-001_ses-01_T1w.json", "anat"), ("sub-001_ses-01_T1w.html", "report"),
                   ("sub-001_ses-01_task-rest_bold.json", "func"),
                   ("sub-001_ses-01_task-rest_bold.html", "report"), ("sub-001_ses-01_mriqc-j1.log", "logs"),
                   # le figure richiamate dai report, per i link relativi
                   ("sub-001_ses-01_T1w_desc-zoomed.svg", "figures"),
                   ("sub-001_ses-01_task-rest_bold_desc-zoomed.svg", "figures")}
    # report autosufficiente: figure incorporate, fuori-cartella e mancanti restano come erano
    (report,) = [d["body"].decode() for d in girder.derivatives if d["name"] == "sub-001_ses-01_T1w.html"]
    assert report.count('src="data:image/svg+xml;base64,') == 1 and 'src="./sub-001/figures/sub-001' not in report
    assert 'href="./sub-001/figures/sub-001_ses-01_T1w_desc-zoomed.svg"' in report  # link lasciati com'erano
    assert 'data="../../etc/passwd.svg"' in report and 'src="./sub-001/figures/missing.svg"' in report
    assert 'href="#About"' in report
    (tool_log,) = [d for d in girder.derivatives if d["datatype"] == "logs"]
    assert tool_log["body"].startswith(b"Command: mriqc ") and b"\nmriqc sintetico avviato" in tool_log["body"]
    # log del job: fasi e output del tool
    log_text = "".join(p["params"].get("log", "") for p in girder.puts if p["id"] == "j1")
    assert "\x1b" not in log_text  # codici ANSI tolti dal log del job
    for atteso in ("Downloading the inputs", "MRIQC running", "mriqc sintetico avviato\n",
                   "MRIQC finished in", "6 derivatives uploaded"):
        assert atteso in log_text
    assert {d["token"] for d in girder.derivatives} == {f"{JOB_TOKEN}-j1"}
    assert all(d["content_type"] == "application/octet-stream" for d in girder.derivatives)
    # un solo POST dei risultati, item per item_id, NaN -> null
    (r,) = girder.results_posts
    assert r["token"] == f"{JOB_TOKEN}-j1"
    assert set(r["payload"]) == {"results", "items"} and isinstance(r["payload"]["results"], dict)
    assert set(r["payload"]["items"]) == {I_T1, I_BOLD}
    assert "NaN" not in r["text"] and "Infinity" not in r["text"]
    assert _find(r["payload"]["items"][I_T1], "snr") == [12.5]
    assert _find(r["payload"]["items"][I_T1], "cjv") == [None]
    assert _find(r["payload"]["items"][I_BOLD], "fd_mean") == [0.25]
    assert _find(r["payload"]["items"][I_BOLD], "snr") == []
    # ordine: upload -> results -> PUT SUCCESS
    ev = [e for e in girder.events if e[0] in ("derivative", "results") or e == ("status", "j1", SUCCESS)]
    assert [e[0] for e in ev] == ["derivative"] * 6 + ["results", "derivative", "status"]  # poi il log del tool
    assert girder.final_statuses("j1") == [SUCCESS]


# ── 4 gzip ───────────────────────────────────────────────────────────────────


def test_04_input_non_compresso_viene_gzippato(girder, run_worker, mq):
    env, _ = mq
    _add(girder)
    run_worker("--max-tasks", "1")
    t1 = env.layout["sub-001/ses-01/anat/sub-001_ses-01_T1w.nii.gz"]
    bold = env.layout["sub-001/ses-01/func/sub-001_ses-01_task-rest_bold.nii.gz"]
    assert t1 == NII_GZ  # gia' gzip: invariato
    assert bold[:2] == b"\x1f\x8b" and gzip.decompress(bold) == NII_RAW


# ── 5-6 errori ───────────────────────────────────────────────────────────────


def test_05_exit_diverso_da_zero_error_con_stderr_nel_log(girder, run_worker, mq):
    env, _ = mq
    env.exit_code, env.stderr = 1, SECRET_STDERR
    _add(girder)
    run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.results_posts == []
    # F1.g: lo stderr va nel log del job e il log intero tra i derivati, anche su errore
    assert [(d["name"], d["datatype"]) for d in girder.derivatives] == [("sub-001_ses-01_mriqc-j1.log", "logs")]
    assert SECRET_STDERR.encode() in girder.derivatives[0]["body"]
    assert SECRET_STDERR in girder.put_text()
    assert "MRIQC failed (exit 1)" in girder.put_text()


def test_06_download_fallito_error_e_mriqc_non_parte(girder, run_worker, mq):
    env, _ = mq
    _add(girder)
    girder.download_status[F_BOLD] = 404
    run_worker("--max-tasks", "1")
    assert env.procs == []
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.derivatives == [] and girder.results_posts == []


# ── 7-8 timeout e cancellazione ──────────────────────────────────────────────


def test_07_timeout_killpg_ed_error(girder, run_worker, mq, monkeypatch):
    env, mod = mq
    env.hang = True
    monkeypatch.setattr(mod, "POLL_SECONDS", 0.2)
    _add(girder, timeout=1)
    run_worker("--max-tasks", "1")
    assert env.killpg_calls, "il processo MRIQC doveva essere terminato con killpg"
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.results_posts == []
    assert [d["datatype"] for d in girder.derivatives] == ["logs"]


def test_08_cancel_durante_il_poll_termina_senza_upload_ne_put_finale(girder, run_worker, mq):
    env, _ = mq
    env.hang = True
    env.on_poll = lambda p: girder.cancel("j1") if p.polls == 2 else None
    _add(girder)
    run_worker("--max-tasks", "1")
    assert env.killpg_calls or env.procs[0].killed
    assert girder.derivatives == [] and girder.results_posts == []
    assert girder.final_statuses("j1") == []


# ── 9 cancellazione dal server su upload/results ─────────────────────────────


@pytest.mark.parametrize("which, code", [("results", 409), ("derivative", 401)])
def test_09_rifiuto_del_server_nessun_put_finale_e_il_loop_continua(girder, run_worker, mq, which, code):
    _add(girder, "j1")
    _add(girder, "j2")
    girder.cancel_on_409.add("j1")
    getattr(girder, f"{which}_status")["j1"] = code
    assert run_worker("--max-tasks", "2") == 0
    assert girder.final_statuses("j1") == []
    assert girder.final_statuses("j2") == [SUCCESS]
    if which == "derivative":  # 401 al primo upload: non si prosegue con gli altri file ne' coi risultati
        assert [d["job"] for d in girder.derivatives].count("j1") == 1
        assert all(r["job"] != "j1" for r in girder.results_posts)


# ── 10 progress ──────────────────────────────────────────────────────────────


def test_10_progress_senza_percorsi_ne_etichette(girder, run_worker, mq):
    env, _ = mq
    _add(girder)
    run_worker("--max-tasks", "1")
    msgs = [p["params"]["progressMessage"] for p in girder.puts if "progressMessage" in p["params"]]
    assert msgs, "attesi messaggi di avanzamento"
    for m in msgs:
        assert "sub-" not in m and "ses-" not in m and "/" not in m and str(env.tmpdir) not in m, m
    assert "sub-" not in girder.put_text() and str(env.tmpdir) not in girder.put_text()
    assert "Command: mriqc '{input_dir}' '{output_dir}' participant --participant-label '***' " in girder.put_text()


# ── 11 pulizia ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("exit_code", [0, 1])
def test_11_tmpdir_rimossa_e_nessuna_scrittura_fuori(girder, run_worker, mq, monkeypatch, tmp_path, exit_code):
    env, _ = mq
    env.exit_code = exit_code
    for d in ("tmp", "cwd", "home"):
        (tmp_path / d).mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    _add(girder)
    run_worker("--max-tasks", "1")
    tmpdir = env.tmpdir
    assert tmpdir.parent == tmp_path / "tmp" and not tmpdir.exists()
    for d in ("tmp", "cwd", "home"):
        assert list((tmp_path / d).iterdir()) == [], d
    work = Path(env.cmd[env.cmd.index("-w") + 1])
    assert tmpdir in work.parents


# ── 12 mai /processing/ ──────────────────────────────────────────────────────


@pytest.mark.parametrize("exit_code", [0, 1])
def test_12_mai_richieste_a_processing(girder, run_worker, mq, exit_code):
    env, _ = mq
    env.exit_code = exit_code
    _add(girder)
    run_worker("--max-tasks", "1")
    assert girder.urls()
    assert not [u for u in girder.urls() if "/processing/" in u]


# ── 13 inputs vuoto ──────────────────────────────────────────────────────────


def test_13_inputs_vuoto_error_senza_avviare_mriqc(girder, run_worker, mq):
    env, _ = mq
    _add(girder, inputs=[])
    run_worker("--max-tasks", "1")
    assert env.procs == [] and girder.downloads == []
    assert girder.final_statuses("j1") == [ERROR]
    assert girder.derivatives == [] and girder.results_posts == []


# ── revisione ────────────────────────────────────────────────────────────────


def test_14_errore_nel_poll_non_lascia_mriqc_orfano(girder, run_worker, mq, monkeypatch):
    env, _ = mq
    env.hang = True

    def boom(self):
        raise RuntimeError("sintetico")

    import hive_worker

    monkeypatch.setattr(hive_worker.Context, "cancelled", boom)
    _add(girder)
    run_worker("--max-tasks", "1")
    assert env.killpg_calls
    assert girder.final_statuses("j1") == [ERROR]


def test_15_download_interrotto_nessun_file_fuori_dalla_tmpdir(girder, run_worker, mq, monkeypatch, tmp_path):
    env, _ = mq
    import hive_worker

    def broken(self, fid):
        yield b"parziale"
        raise ConnectionError("sintetico")

    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.setattr(hive_worker.Context, "download", broken)
    _add(girder)
    run_worker("--max-tasks", "1")
    assert girder.final_statuses("j1") == [ERROR] and env.procs == []
    assert list((tmp_path / "tmp").iterdir()) == []


def test_16_due_input_stessa_modalita_solo_il_primo(girder, run_worker, mq):
    dup = INPUTS + [{"item_id": "e5" * 12, "file_id": F_T1, "modality": "T1w", "datatype": "anat"}]
    _add(girder, inputs=dup)
    run_worker("--max-tasks", "1")
    assert [d["id"] for d in girder.downloads].count(F_T1) == 1
    assert set(girder.results_posts[0]["payload"]["items"]) == {I_T1, I_BOLD}


def test_16b_modalita_non_gestite_saltate(girder, run_worker, mq):
    """Un FLAIR della sessione non fa fallire il job: si salta; solo FLAIR -> ERROR senza MRIQC."""
    env, _ = mq
    flair = {"item_id": "f6" * 12, "file_id": "f7" * 12, "modality": "FLAIR", "datatype": "anat"}
    _add(girder, inputs=INPUTS + [flair])
    run_worker("--max-tasks", "1")
    assert flair["file_id"] not in [d["id"] for d in girder.downloads]
    assert set(girder.results_posts[0]["payload"]["items"]) == {I_T1, I_BOLD}


def test_16c_solo_modalita_non_gestite_error(girder, run_worker, mq):
    env, _ = mq
    _add(girder, inputs=[{"item_id": "f6" * 12, "file_id": "f7" * 12, "modality": "FLAIR", "datatype": "anat"}])
    run_worker("--max-tasks", "1")
    assert env.procs == [] and girder.downloads == [] and girder.final_statuses("j1") == [ERROR]


@pytest.mark.parametrize("over", [{"session_label": "../x"}, {"participant_label": "a b"}])
def test_17_etichette_non_valide_error_senza_avviare_mriqc(girder, run_worker, mq, over):
    env, _ = mq
    _add(girder, **over)
    run_worker("--max-tasks", "1")
    assert env.procs == [] and girder.downloads == [] and girder.final_statuses("j1") == [ERROR]


def test_18_progress_periodico_durante_il_poll(girder, run_worker, mq, monkeypatch):
    env, mod = mq
    env.polls_before_exit = 7
    monkeypatch.setattr(mod, "PROGRESS_EVERY", 2)
    _add(girder)
    run_worker("--max-tasks", "1")
    running = [p for p in girder.puts if p["params"].get("progressMessage") == "MRIQC running"]
    assert len(running) >= 3  # 1 iniziale + periodici


# ── nomi BIDS degli input ────────────────────────────────────────────────────


def test_19_nome_bids_originale_con_entita_e_due_run_della_stessa_modalita(girder, run_worker, mq):
    """Lo `stem` mandato dal server conserva acq-/run-: due T1w non si sovrascrivono piu'."""
    env, _ = mq
    run2 = {"item_id": "e5" * 12, "file_id": "e6" * 12, "modality": "T1w", "datatype": "anat",
            "stem": "sub-001_ses-01_acq-mprage_run-2_T1w"}
    girder.files["e6" * 12] = NII_GZ
    inputs = [{**INPUTS[0], "stem": "sub-001_ses-01_acq-mprage_run-1_T1w"}, run2,
              {**INPUTS[1], "stem": "sub-001_ses-01_task-nback_bold"}]
    _add(girder, inputs=inputs)
    run_worker("--max-tasks", "1")
    assert set(env.layout) >= {"sub-001/ses-01/anat/sub-001_ses-01_acq-mprage_run-1_T1w.nii.gz",
                               "sub-001/ses-01/anat/sub-001_ses-01_acq-mprage_run-2_T1w.nii.gz",
                               "sub-001/ses-01/func/sub-001_ses-01_task-nback_bold.nii.gz"}
    names = {d["name"] for d in girder.derivatives}
    assert {"sub-001_ses-01_acq-mprage_run-2_T1w.json", "sub-001_ses-01_acq-mprage_run-2_T1w.html",
            "sub-001_ses-01_task-nback_bold.json"} <= names
    items = girder.results_posts[0]["payload"]["items"]
    assert set(items) == {I_T1, "e5" * 12, I_BOLD} and _find(items["e5" * 12], "snr") == [12.5]


@pytest.mark.parametrize("stem", ["../../x_T1w", "sub-002_ses-01_T1w", "sub-001_ses-01_bold", "sub-001_ses-01_acq-a b_T1w"])
def test_20_stem_non_coerente_si_ricostruisce_dalla_modalita(girder, run_worker, mq, stem):
    env, _ = mq
    _add(girder, inputs=[{**INPUTS[0], "stem": stem}])
    run_worker("--max-tasks", "1")
    assert "sub-001/ses-01/anat/sub-001_ses-01_T1w.nii.gz" in env.layout
    assert girder.final_statuses("j1") == [SUCCESS]


def test_21_bold_senza_task_prende_task_rest(girder, run_worker, mq):
    env, _ = mq
    _add(girder, inputs=[{**INPUTS[1], "stem": "sub-001_ses-01_run-1_bold"}])
    run_worker("--max-tasks", "1")
    assert "sub-001/ses-01/func/sub-001_ses-01_task-rest_bold.nii.gz" in env.layout


def test_22_figure_solo_se_il_server_lo_consente(girder, run_worker, mq):
    """Derivati fuori dal dataset della sessione: chi li legge potrebbe non vedere le immagini sorgente."""
    _add(girder, embed_report_figures=False)
    run_worker("--max-tasks", "1")
    (report,) = [d["body"].decode() for d in girder.derivatives if d["name"] == "sub-001_ses-01_T1w.html"]
    assert "data:image" not in report and 'src="./sub-001/figures/' in report


def test_23_report_troppo_grande_resta_senza_figure(girder, run_worker, mq, monkeypatch):
    import hive_worker.report as rep

    monkeypatch.setattr(rep, "MAX_REPORT_BYTES", 100)
    _add(girder)
    run_worker("--max-tasks", "1")
    (report,) = [d["body"].decode() for d in girder.derivatives if d["name"] == "sub-001_ses-01_T1w.html"]
    assert "data:image" not in report and girder.final_statuses("j1") == [SUCCESS]


@pytest.mark.parametrize("sl,expected", [(None, "sub-001_T1w"), ("01", "sub-001_ses-01_T1w")])
def test_input_stem_scarta_una_sessione_estranea(sl, expected):
    from hive_worker.mriqc import input_stem

    assert input_stem({"modality": "T1w", "stem": "sub-001_ses-01_T1w"}, "001", sl) == expected
