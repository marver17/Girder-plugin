"""Stessi risultati del comando locale: figure del report, sidecar/file ereditati, config, gruppo.
Solo dati sintetici."""

import json
import re
import sys
from pathlib import Path

import pytest

import hive_worker as dw
from hive_worker import mriqc, runner
from test_mriqc import F_T1, I_T1, NII_GZ
from test_runner_dataset import FakeCtx, FakeGC

CONFIG = "config-20261223-161920_f2e923e9-d8bc-42fd-ad51-9a21f7b131eb.toml"

def _script():
    return "\n".join([
        "import json, pathlib, sys",
        "inp, out = map(pathlib.Path, sys.argv[1:3])",
        "seen = {p.relative_to(inp).as_posix(): p.read_bytes().decode('latin1') "
        "for p in inp.rglob('*') if p.is_file() and p.suffix != '.gz'}",
        "print('SEEN ' + json.dumps(seen, sort_keys=True))",
        "fig = out / 'sub-001' / 'figures' / 'sub-001_ses-01_desc-zoomed_T1w.svg'",
        "fig.parent.mkdir(parents=True); fig.write_text('<svg/>')",
        "ref = './sub-001/figures/' + fig.name",
        "(out / 'sub-001_ses-01_T1w.html').write_text("
        "f'<img src=\"{ref}\"><a href=\"{ref}\">x</a><a href=\"https://example.org/a.svg\">e</a>')",
        "anat = out / 'sub-001' / 'ses-01' / 'anat'; anat.mkdir(parents=True)",
        "(anat / 'sub-001_ses-01_T1w.json').write_text('{}')",
        f"(out / 'logs').mkdir(); (out / 'logs' / '{CONFIG}').write_text('[execution]')",
    ])


TOY = {
    "tool": "toy", "title": "Toy", "inputs": {"mode": "all_matching", "modalities": ["T1w"], "layout": "bids"},
    "command": [sys.executable, "-c", _script().replace("{", "{{").replace("}", "}}"), "{input_dir}", "{output_dir}"],
    "results": {"per_input": {"derivatives": ["**/{stem}.html", "**/{stem}.json"]}},
}


def _job(girder, registry, monkeypatch, embed=True, **extra):
    import functools

    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)
    registry["toy"] = functools.partial(runner.run_manifest, manifest=TOY)
    girder.files[F_T1] = NII_GZ
    inp = {"item_id": I_T1, "file_id": F_T1, "modality": "T1w", "datatype": "anat",
           **extra.pop("input_extra", {})}
    girder.add_job("j1", "toy", participant_label="001", session_label="01", timeout=60, inputs=[inp],
                   embed_report_figures=embed, manifest_digest=runner.digest(TOY), **extra)


def _uploaded_paths(derivatives):
    """Percorso di ogni file caricato rispetto alla radice della pipeline, come lo crea Girder."""
    where = {"report": "", "logs": "logs/", "figures": "sub-001/figures/", "anat": "sub-001/ses-01/anat/"}
    return {where[d["datatype"]] + d["name"]: d["body"] for d in derivatives}


def test_i_link_relativi_del_report_si_risolvono_tra_i_file_caricati(girder, run_worker, registry, monkeypatch):
    _job(girder, registry, monkeypatch)
    run_worker()
    assert girder.final_statuses("j1") == [dw.SUCCESS], girder.put_text()
    up = _uploaded_paths(girder.derivatives)
    html = up["sub-001_ses-01_T1w.html"].decode()
    refs = [r for r in re.findall(r'(?:src|href)="([^"#]+)"', html) if not r.startswith(("data:", "http"))]
    assert refs and all(r.removeprefix("./") in up for r in refs), (refs, sorted(up))
    assert f"logs/sub-001_ses-01_{CONFIG}" in up  # il config di MRIQC, distinto per sessione


def test_figure_non_caricate_fuori_dal_dataset(girder, run_worker, registry, monkeypatch):
    _job(girder, registry, monkeypatch, embed=False)
    run_worker()
    assert not [d for d in girder.derivatives if d["datatype"] == "figures"]


def test_sidecar_ed_ereditati_nella_cartella_di_input(girder, run_worker, registry, monkeypatch):
    girder.files.update({"1" * 24: b'{"side": 1}', "2" * 24: b'{"Name": "vero"}', "3" * 24: b'{"root": 1}',
                         "4" * 24: b"evil"})
    _job(girder, registry, monkeypatch,
         input_extra={"sidecars": [{"file_id": "1" * 24, "ext": ".json"}, {"file_id": "4" * 24, "ext": "/../x"}]},
         aux=[{"file_id": "2" * 24, "path": "dataset_description.json"}, {"file_id": "3" * 24, "path": "T1w.json"},
              {"file_id": "4" * 24, "path": "../fuori.json"}, {"file_id": "4" * 24, "path": "/etc/x.json"}])
    run_worker()
    assert girder.final_statuses("j1") == [dw.SUCCESS], girder.put_text()
    log = "".join(p["params"].get("log", "") for p in girder.puts)
    seen = json.loads(re.search(r"SEEN (\{.*\})\n", log).group(1))
    assert seen == {"T1w.json": '{"root": 1}', "dataset_description.json": '{"Name": "vero"}',
                    "sub-001/ses-01/anat/sub-001_ses-01_T1w.json": '{"side": 1}'}


def test_opzioni_mriqc_come_da_cli_e_no_sub_fisso():
    m = runner.MANIFESTS["mriqc"]
    assert "--no-sub" in m["command"] and not [s for s in m["params"].values() if "sub" in s.get("flag", "")]
    assert runner._flag_args(m, {}) == ["--verbose-reports"]
    sent = {"nprocs": 8, "omp_nthreads": 2, "mem_gb": 12, "fd_thres": 0.5, "species": "rat", "despike": True,
            "deoblique": True, "fft_spikes_detector": True, "ants_float": True, "verbose_reports": False,
            "start_idx": 0, "stop_idx": 100, "random_seed": 7}
    assert " ".join(runner._flag_args(m, sent)) == (
        "--nprocs 8 --omp-nthreads 2 --mem-gb 12 --random-seed 7 --species rat --fd_thres 0.5 --despike --deoblique "
        "--fft-spikes-detector --ants-float --start-idx 0 --stop-idx 100")


def test_gruppo_scarica_solo_gli_iqm_e_crea_i_segnaposto(tmp_path, monkeypatch):
    m = runner.MANIFESTS["mriqc-group"]
    assert m["command"][3] == "group" and "--no-sub" in m["command"]
    code = ("import json, pathlib, sys; inp, out = map(pathlib.Path, sys.argv[1:]); "
            "r = lambda d: sorted(p.relative_to(d).as_posix() for p in d.rglob('*') if p.is_file()); "
            "(out / 'group_T1w.tsv').write_text(json.dumps([r(inp), r(out)]))")
    toy = {**m, "command": [sys.executable, "-c", code, "{input_dir}", "{output_dir}"], "version_command": None}
    stem = "sub-01/ses-01/anat/sub-01_ses-01_T1w"
    gc = FakeGC({
        "dataset_description.json": [("dataset_description.json", b'{"Name": "x"}')],
        "sub-01": {"raw.nii.gz": [("raw.nii.gz", b"raw")]},
        "derivatives": {"mriqc": {
            "sub-01": {"ses-01": {"anat": {"j": [("sub-01_ses-01_T1w+iqms.json", b"{}")],
                                            "p": [("sub-01_ses-01_T1w+iqms.parquet", b"PAR1")]}},
                       "figures": {"f": [("sub-01_ses-01_desc-a_T1w.svg", b"<svg/>")]}},
            "r": [("sub-01_ses-01_T1w.html", b"x")]}},
    })
    ctx = FakeCtx(tmp_path, gc)
    sent = []
    ctx.cancelled = lambda: False
    ctx.flush_tool_log = lambda: None
    ctx.upload_target_file = lambda path, d: sent.append((Path(path).name, d, Path(path).read_text()))
    out = runner._run_dataset(ctx, {"target": {"folder_id": "root", "size": 0}}, toy)
    name, where, text = sent[0]
    assert (name, where) == ("group_T1w.tsv", "root")
    assert json.loads(text) == [["dataset_description.json", stem + ".nii.gz"], [stem + "+iqms.parquet"]]
    assert out["results"]["report_uploaded"] is True


def test_metriche_dal_parquet_di_mriqc_26(tmp_path, monkeypatch):
    """MRIQC 26: il +iqms.json ha solo i metadati, i valori stanno nel parquet accanto."""
    import types

    path = tmp_path / "sub-01_T1w+iqms.json"
    path.write_text('{"bids_meta": {}}')
    assert mriqc.read_metrics(path) == {"bids_meta": {}}  # versioni precedenti: valori nel JSON

    class Frame:
        def to_json(self, orient):
            return '[{"cjv": 1.5, "fd_mean": null}]'

    path.with_suffix(".parquet").write_bytes(b"PAR1")
    monkeypatch.setitem(sys.modules, "pandas", types.SimpleNamespace(read_parquet=lambda p: Frame()))
    assert mriqc.read_metrics(path) == {"cjv": 1.5, "fd_mean": None}


def test_scelta_del_file_delle_metriche(tmp_path):
    stem = "sub-01_task-rest_bold"
    names = [f"{stem}{s}.json" for s in ("", "+iqms", "_timeseries")]
    paths = [tmp_path / n for n in names]
    assert mriqc.pick_metrics(paths, stem) == paths[1]
    assert mriqc.pick_metrics([paths[2], paths[0]], stem) == paths[0]
    assert mriqc.pick_metrics([paths[2]], stem) == paths[2]  # glob di un altro tool: il primo
    assert mriqc.pick_metrics([], stem) is None


def test_parquet_vuoto_errore_chiaro(tmp_path, monkeypatch):
    import types

    path = tmp_path / "sub-01_T1w+iqms.json"
    path.write_text("{}")
    path.with_suffix(".parquet").write_bytes(b"PAR1")
    frame = types.SimpleNamespace(to_json=lambda orient: "[]")
    monkeypatch.setitem(sys.modules, "pandas", types.SimpleNamespace(read_parquet=lambda p: frame))
    with pytest.raises(RuntimeError, match="empty IQM"):
        mriqc.read_metrics(path)


def test_gruppo_su_derivati_25_1_chiede_di_rilanciare(tmp_path):
    gc = FakeGC({"derivatives": {"mriqc": {"sub-01": {"anat": {"j": [("sub-01_T1w.json", b"{}")]}}}}})
    ctx = FakeCtx(tmp_path, gc)
    ctx.cancelled = lambda: False
    with pytest.raises(RuntimeError, match="rerun the sessions with MRIQC 26"):
        runner._run_dataset(ctx, {"target": {"folder_id": "root", "size": 0}}, runner.MANIFESTS["mriqc-group"])


def test_notrack_fisso_in_ogni_comando_mriqc():
    """Nessun dato di utilizzo verso i NiPreps: non e' un parametro, quindi non si puo' disattivare."""
    for tool in ("mriqc", "mriqc-group"):
        m = runner.MANIFESTS[tool]
        assert "--notrack" in m["command"]
        assert not [s for s in m["params"].values() if "track" in s.get("flag", "")]
    source = Path(__file__).resolve().parents[1] / "hive_worker/mriqc.py"
    assert '"--notrack"' in source.read_text()


@pytest.mark.parametrize("stack", ["testing", "full"])
def test_stack_di_deploy_con_worker_mriqc_push(stack):
    """MRIQC va sul modello push: gli stack costruiscono il worker 26 e non hanno worker Celery."""
    import yaml

    repo = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((repo / f"deploy/{stack}/docker-compose.yml").read_text())["services"]
    push = services["diadema-pull-worker"]
    assert push["build"]["dockerfile"] == "hive-worker/mriqc.Dockerfile"
    assert push["environment"]["WORKER_SECRET"] == "${DIADEMA_WORKER_SECRET:-}"
    assert "diadema-mriqc-worker" not in services
    assert push["environment"]["WORKER_TOOLS"] == "mriqc,mriqc-group"
    if stack == "full":  # HTTPS verso nginx: deve fidarsi della CA interna
        ca = push["environment"]["REQUESTS_CA_BUNDLE"]
        assert any(str(v).endswith(f"{ca.rsplit('/', 1)[0]}:ro") for v in push.get("volumes", [])), push.get("volumes")


@pytest.mark.parametrize("derivative, found", [("mriqc-abc", True), ("../x", False), ("other", False)])
def test_gruppo_legge_la_variante_scelta_da_girder(tmp_path, derivative, found):
    stem = "sub-01_ses-01_T1w+iqms.parquet"
    gc = FakeGC({"derivatives": {"mriqc-abc": {"sub-01": {"ses-01": {"anat": {"p": [(stem, b"PAR1")]}}}}}})
    ctx = FakeCtx(tmp_path, gc)
    ctx.cancelled, ctx.flush_tool_log = lambda: False, lambda: None
    ctx.upload_target_file = lambda path, d: None
    toy = {**runner.MANIFESTS["mriqc-group"], "version_command": None, "command": [
        sys.executable, "-c", "import pathlib, sys; (pathlib.Path(sys.argv[1]) / 'group_T1w.tsv').touch()",
        "{output_dir}"]}
    params = {"target": {"folder_id": "root", "size": 0}, "derivative": derivative}
    if found:
        assert runner._run_dataset(ctx, params, toy)["results"]["report_uploaded"] is True
    else:
        with pytest.raises(ValueError, match="invalid derivative"):
            runner._run_dataset(ctx, params, toy)
