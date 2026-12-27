"""Suite di comandi: `h.<suite>.<Comando>.run(...)` e `girder-bids tools` raggruppato, tutto dai manifest."""
import pytest
from fake import MANIFESTS
from test_unit import gc, h, ses, state  # noqa: F401 (fixture)

import girder_bids
from girder_bids import cli


def _manifest(cli_name, suite="toybox"):
    return {"cli": cli_name, "description": f"Runs {cli_name}", "inputs": {"mode": "all_matching"}, "params": {},
            "suite": {"id": suite, "title": suite.title()}}


@pytest.fixture
def suite_gc(gc):
    gc.routes[("GET", "bids_hive/tools")] = {
        **MANIFESTS, "toybox-copy": _manifest("ToyCopy"), "toybox-mask": _manifest("@toyMask.sh"),
        "toybox-strip": _manifest("3dStrip"), "mriqc-extra": _manifest("Extra", "mriqc")}
    gc.routes[("POST", "bids_hive/session/e1/run/toybox-copy")] = {"job_id": "j1"}
    return gc


def test_commands_of_a_suite(h, suite_gc):
    assert h.toybox.ToyCopy.id == "toybox-copy" and h.toybox_copy.id == "toybox-copy"
    assert getattr(h.toybox, "3dStrip").id == "toybox-strip"
    assert getattr(h.toybox, "@toyMask_sh").id == "toybox-mask"
    assert "ToyCopy" in repr(h.toybox) and "ToyCopy" in dir(h.toybox) and "toybox" in dir(h)
    assert "h.toybox.ToyCopy.run(" in h.toybox.ToyCopy._usage()
    assert 'getattr(h.toybox, "3dStrip").run(' in getattr(h.toybox, "3dStrip")._usage()
    assert h.toybox.ToyCopy.run(ses(h)).job_id == "j1"
    # suite con l'id di un tool: h.<tool> resta il tool e ne vede i comandi
    assert h.mriqc.id == "mriqc" and h.mriqc.Extra.id == "mriqc-extra"
    assert "Extra" in repr(h.mriqc) and "Extra" in dir(h.mriqc)
    with pytest.raises(girder_bids.ToolNotAvailable, match="ToyCopy"):
        h.toybox.Nope
    with pytest.raises(AttributeError):
        h.mriqc.Nope


def test_tools_grouped_by_suite(h, suite_gc, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_connect", lambda args: h)
    assert cli.main(["tools"]) == 0
    out = capsys.readouterr().out
    plain, grouped = out.split("Toybox (h.toybox):")
    assert "bids-validator" in plain and "toybox" not in plain and "ToyCopy" in grouped and "@toyMask.sh" in grouped
