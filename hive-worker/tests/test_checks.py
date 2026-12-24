"""Controlli all'avvio (licenza FreeSurfer, `min_version`), con licenze e `mris_volmask` finti."""

import os
import stat
import sys

import pytest

import hive_worker as dw
from hive_worker import checks, runner

KEY = "FSsecretKEY123"
GOOD = f"lab@example.org\n12345\n *Cabc\n {KEY}\n"

# come FreeSurfer 8.1: controlla la licenza, poi fallisce sul soggetto che non esiste
VOLMASK = '''#!%s
import os, sys
if "bad" in open(os.environ["FS_LICENSE"]).read():
    sys.exit("ERROR: Invalid FreeSurfer license key found in license file " + os.environ["FS_LICENSE"])
sys.exit("could not load surface")
'''


@pytest.fixture
def lic(monkeypatch, tmp_path):
    exe = tmp_path / "mris_volmask"
    exe.write_text(VOLMASK % sys.executable)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    path = tmp_path / "license.txt"
    monkeypatch.setenv("FS_LICENSE", str(path))
    return path


def test_licenza_valida(lic):
    lic.write_text(GOOD)
    assert checks.freesurfer_license() is None



def test_binario_non_eseguibile_non_conferma_la_licenza(lic, caplog):
    lic.write_text(GOOD)
    (lic.parent / "mris_volmask").write_text("#!/bin/sh\nexit 127\n")
    assert checks.freesurfer_license() is None
    assert "not verified" in caplog.text

@pytest.mark.parametrize("text, reason", [
    (None, "not found"), ("", "format"), ("lab@example.org\nabc\nx\n", "format"),
    (GOOD.replace("*C", "bad"), "rejected"),
])
def test_licenza_mancante_o_rifiutata(lic, text, reason):
    if text is not None:
        lic.write_text(text)
    found = checks.freesurfer_license()
    assert reason in found and KEY not in found


def test_tool_disabilitato_con_il_motivo(lic, registry, monkeypatch, caplog):
    monkeypatch.setattr(dw, "DISABLED", {})
    monkeypatch.setattr(checks, "DISABLED", dw.DISABLED)
    monkeypatch.setattr(runner, "MANIFESTS", {})
    registry.update(freesurfer=print, mriqc=print)
    checks.disable_unusable()
    assert list(registry) == ["mriqc"] and "not found" in dw.DISABLED["freesurfer"]
    assert "freesurfer disabled" in caplog.text


@pytest.mark.parametrize("output, minimum, reason", [
    ("freesurfer-linux-rocky8_x86_64-8.1.0-20250718-f30dfed", "8.1.0", None),
    ("MRIQC v26.1.1", "26.0", None), ("v26", "26.0", "detected"), ("tool 26.0", "26.0.0", None),
    ("freesurfer-7.4.1", "8.1.0", "older"), ("MRIQC v25.10.0", "26.0", "older"), ("boh", "1.0", "detected"),
])
def test_min_version(output, minimum, reason):
    manifest = {"min_version": minimum, "version_command": [sys.executable, "-c", f"print({output!r})"]}
    found = checks.too_old(manifest)
    assert found is None if reason is None else reason in found


def test_min_version_nel_manifest_del_worker(tmp_path):
    text = (runner.MANIFEST_DIR / "freesurfer.yaml").read_text()
    (tmp_path / "freesurfer.yaml").write_text(text.replace('min_version: "8.1.0"', "min_version: 8.1"))
    with pytest.raises(ValueError, match="min_version"):
        runner.load_manifests(tmp_path)
