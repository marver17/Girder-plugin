"""Test I4: runner generico in mode dataset (bids-validator) con un ctx finto e un comando simulato.

  - download dell'intera cartella con i nomi dei file, `exclude`, nomi non sicuri, link e duplicati saltati;
  - spazio su disco controllato prima di scaricare;
  - exit 16 del validatore = successo (gli errori sono avvisi), un codice non ammesso = errore;
  - report caricato in reports/ e riassunto (conteggi, primi problemi) nei risultati.
Solo dati sintetici.
"""

import copy
import json
import sys
from pathlib import Path

import pytest

from hive_worker import runner

REPORT = {
    "issues": {
        "issues": [
            {"code": "README_FILE_MISSING", "severity": "warning", "location": "/dataset_description.json"},
            {"code": "NIFTI_HEADER_UNREADABLE", "severity": "error", "location": "/sub-01/anat/sub-01_T1w.nii.gz"},
            {"code": "NIFTI_HEADER_UNREADABLE", "severity": "error", "location": "/sub-02/anat/sub-02_T1w.nii.gz"},
        ],
        "codeMessages": {"NIFTI_HEADER_UNREADABLE": "We were unable to parse header data from this NIfTI file."},
    },
    "summary": {"totalFiles": 4, "schemaVersion": "1.0.0", "subjects": ["01", "02"]},
}


class FakeGC:
    """Albero di cartelle/item/file come lo restituisce Girder."""

    def __init__(self, tree):
        self.folders, self.items, self.files, self.content = {}, {}, {}, {}
        self._add("root", tree)

    def _add(self, fid, node):
        self.folders[fid], self.items[fid] = [], []
        for name, value in node.items():
            if isinstance(value, dict):
                sub = f"{fid}/{name}"
                self.folders[fid].append({"_id": sub, "name": name})
                self._add(sub, value)
            else:  # item: lista di (nome file, contenuto o None per un link)
                iid = f"{fid}#{name}"
                self.items[fid].append({"_id": iid, "name": name})
                self.files[iid] = []
                for fname, data in value:
                    file_id = f"{iid}/{fname}"
                    self.files[iid].append({"_id": file_id, "name": fname, **({"linkUrl": "x"} if data is None else {})})
                    self.content[file_id] = data

    def downloadFileAsIterator(self, file_id):
        yield self.content[file_id]


class FakeCtx:
    """Le due letture del job (`list_folder`, `download`) sopra l'albero finto."""

    def __init__(self, tmp_path, gc):
        self.tmpdir, self.gc = str(tmp_path / "job"), gc

        Path(self.tmpdir).mkdir()
        self.uploads, self.logs, self.tool_log = [], [], None

    def list_folder(self, fid):
        return {"folders": self.gc.folders[fid],
                "files": [{"_id": f["_id"], "name": f["name"], "link": "linkUrl" in f}
                          for item in self.gc.items[fid] for f in self.gc.files[item["_id"]]]}

    def download(self, file_id):
        yield from self.gc.downloadFileAsIterator(file_id)

    def progress(self, *a):
        pass

    def log(self, text):
        self.logs.append(text)

    def open_tool_log(self):
        self.tool_log = str(Path(self.tmpdir) / "tool.log")
        return open(self.tool_log, "ab")

    def flush_tool_log(self):
        pass

    def cancelled(self):
        return False

    def upload_target_file(self, path, dir):
        self.uploads.append((dir, Path(path).name, Path(path).read_bytes()))
        return "item"


TREE = {
    "dataset_description.json": [("dataset_description.json", b'{"Name": "x"}')],
    ".bidsignore": [(".bidsignore", b"extra/\n")],
    "sub-01": {"anat": {"sub-01_T1w.nii.gz": [("sub-01_T1w.nii.gz", b"nii"), ("sub-01_T1w.json", b"{}")]}},
    "derivatives": {"mriqc": {"r.html": [("r.html", b"html")]}},
    "..": {"x": [("x", b"escape")]},
    "link": [("link.nii.gz", None)],
}


def _manifest(tmp_path, exit_code=16, report=True):
    """Il manifest vero di bids-validator con un comando che simula il validatore (script su file: le
    graffe nel comando sarebbero segnaposti)."""
    m = copy.deepcopy(runner.MANIFESTS["bids-validator"])
    script = tmp_path / "fake_validator.py"
    script.write_text(
        "import json, os, sys\n"
        "files = sorted(os.path.relpath(os.path.join(d, f), sys.argv[1]) for d, _, fs in os.walk(sys.argv[1]) for f in fs)\n"
        + (f"json.dump(dict({REPORT!r}, files=files), open(sys.argv[2], 'w'))\n" if report else "")
        + f"sys.exit({exit_code})\n")
    m["command"] = [sys.executable, str(script), "{input_dir}", "{output_dir}/report.json"]
    m.pop("version_command")
    return m


def _params(size=10):
    return {"tool_id": "bids-validator", "manifest_digest": "d", "timeout": 60,
            "target": {"kind": "bids_import.staging", "folder_id": "root", "size": size}}


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(runner, "digest", lambda m: "d")


def test_dataset_downloaded_validated_and_summarized(tmp_path):
    ctx = FakeCtx(tmp_path, FakeGC(TREE))
    out = runner.run_manifest(ctx, _params(), _manifest(tmp_path))
    (dir, name, body), = ctx.uploads
    assert (dir, name) == ("reports", "report.json")
    # file scaricati con i loro nomi; derivatives/ escluso, nome '..' e link saltati
    assert json.loads(body)["files"] == [".bidsignore", "dataset_description.json",
                                         "sub-01/anat/sub-01_T1w.json", "sub-01/anat/sub-01_T1w.nii.gz"]
    res = out["results"]
    assert res["valid"] is False and res["errors"] == 2 and res["warnings"] == 1
    assert res["codes"][0] == {"code": "NIFTI_HEADER_UNREADABLE", "severity": "error", "count": 2,
                               "message": "We were unable to parse header data from this NIfTI file."}
    assert [i["severity"] for i in res["issues"]] == ["error", "error", "warning"]
    assert res["files"] == 4 and "subjects" not in res
    assert res["bids-validator_version"] == "unknown"  # nessun version_command nel manifest di prova
    assert set(out) == {"results"}  # corpo di /target/results


def test_exit_code_not_allowed_is_an_error(tmp_path):
    ctx = FakeCtx(tmp_path, FakeGC(TREE))
    with pytest.raises(RuntimeError, match="failed \\(exit 3\\)"):
        runner.run_manifest(ctx, _params(), _manifest(tmp_path, exit_code=3))
    assert ctx.uploads == []


def test_missing_report_is_an_error(tmp_path):
    ctx = FakeCtx(tmp_path, FakeGC(TREE))
    with pytest.raises(RuntimeError, match="no report"):
        runner.run_manifest(ctx, _params(), _manifest(tmp_path, exit_code=0, report=False))


def test_not_enough_disk_space_fails_before_download(tmp_path):
    gc = FakeGC(TREE)
    gc.downloadFileAsIterator = lambda file_id: pytest.fail("downloaded")
    with pytest.raises(RuntimeError, match="disk space"):
        runner.run_manifest(FakeCtx(tmp_path, gc), _params(size=10**18), _manifest(tmp_path))


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "a\\b", "a\0b"])
def test_unsafe_names(name):
    assert not runner._safe_name(name)


def test_safe_names_keep_dotfiles():
    assert runner._safe_name(".bidsignore") and runner._safe_name("sub-01_T1w.nii.gz")


def test_dataset_manifest_rejects_session_placeholders(tmp_path):
    raw = (Path(runner.MANIFEST_DIR) / "bids-validator.yaml").read_text()
    (tmp_path / "bad.yaml").write_text(raw.replace('"{input_dir}",', '"{input_dir}", "{participant}",'))
    with pytest.raises(ValueError, match="placeholders"):
        runner.load_manifests(tmp_path)


def test_report_too_large_keeps_the_summary(tmp_path):
    """Upload del report rifiutato (413 oltre il limite di Girder): il riassunto arriva comunque."""
    ctx = FakeCtx(tmp_path, FakeGC(TREE))

    def refuse(path, dir):
        raise RuntimeError("HTTP 413")
    ctx.upload_target_file = refuse
    res = runner.run_manifest(ctx, _params(), _manifest(tmp_path))["results"]
    assert res["errors"] == 2 and res["report_uploaded"] is False


def test_cancel_during_download_stops_before_the_tool(tmp_path):
    ctx = FakeCtx(tmp_path, FakeGC(TREE))
    ctx.cancelled = lambda: True
    assert runner.run_manifest(ctx, _params(), _manifest(tmp_path)) is None
    assert ctx.uploads == []


def test_unexpected_report_format(tmp_path):
    report = tmp_path / "r.json"
    report.write_text('{"issues": []}')
    with pytest.raises(RuntimeError, match="unexpected bids-validator report format"):
        runner.summarize_bids_validator(report, "v")
