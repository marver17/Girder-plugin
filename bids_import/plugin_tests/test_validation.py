"""
Test I4c: validazione dell'intero dataset con bids-validator (job BIDS Hive sul bersaglio
"bids_import.dataset").

  - si valida uno staging (o un dataset promosso) con WRITE; con solo READ si legge lo stato;
  - una cartella qualunque non e' un bersaglio; senza manifest approvato niente lancio; senza BIDS Hive 501;
  - la validazione non blocca la promozione e il suo stato viaggia con la cartella; cancel.
Solo dati sintetici.
"""
from pathlib import Path

import pytest
import yaml
from girder.models.folder import Folder
from girder.models.setting import Setting
from girder_jobs.models.job import Job

from .test_bids_import import _promote, _staged

pytestmark = [pytest.mark.plugin("jobs"), pytest.mark.plugin("worker"), pytest.mark.plugin("bids_hive"),
              pytest.mark.plugin("bids_import")]

MANIFEST = yaml.safe_load((Path(__file__).resolve().parents[2]
                           / "hive-worker/hive_worker/manifests/bids-validator.yaml").read_text())


@pytest.fixture
def approved(server):
    from girder_bids_hive.settings import PluginSettings

    Setting().set(PluginSettings.TOOL_MANIFESTS, {"bids-validator": MANIFEST})


def _validate(server, user, folder, **params):
    return server.request(path=f"/bids_import/dataset/{folder['_id']}/validate", method="POST", user=user,
                          params=params)


def _state(server, user, folder):
    resp = server.request(path=f"/bids_import/dataset/{folder['_id']}/validation", user=user)
    assert resp.status == "200 OK", resp.json
    return resp.json


def test_validate_a_staging(server, people, approved):
    staging = _staged(server, people)
    resp = _validate(server, people["uploader"], staging)
    assert resp.status == "200 OK", resp.json
    job = Job().load(resp.json["job_id"], force=True)
    assert job["diademaTarget"] == {"kind": "bids_import.dataset", "folderId": str(staging["_id"])}
    assert job["diademaCaps"] == ["bids-validator"] and job["public"] is False
    assert _state(server, people["uploader"], staging) == {"status": "queued", "job_id": resp.json["job_id"]}
    assert _validate(server, people["uploader"], staging).status.startswith("409")


def test_validation_needs_write_and_a_dataset(server, people, approved):
    staging = _staged(server, people)
    assert _validate(server, people["stranger"], staging).status.startswith("403")
    plain = Folder().createFolder(people["collection"], "plain", parentType="collection", creator=people["admin"])
    resp = _validate(server, people["uploader"], plain)
    assert resp.status.startswith("400") and "Not a BIDS dataset" in resp.json["message"]


def test_validator_must_be_approved(server, people):
    resp = _validate(server, people["uploader"], _staged(server, people))
    assert resp.status.startswith("400") and "approved manifest" in resp.json["message"]


def test_without_bids_hive_validation_is_not_available(server, people, approved, monkeypatch):
    import girder.plugin

    monkeypatch.setattr(girder.plugin, "loadedPlugins", lambda: ["bids_import"])
    assert _validate(server, people["uploader"], _staged(server, people)).status.startswith("501")


def test_promotion_is_not_blocked_and_state_travels(server, people, approved):
    staging = _staged(server, people)
    job_id = _validate(server, people["uploader"], staging).json["job_id"]
    resp = _promote(server, people["uploader"], staging)
    assert resp.status == "200 OK", resp.json
    dataset = Folder().load(resp.json["folder"]["_id"], force=True)
    # stesso id dopo la promozione: lo stato e la guardia del job restano validi; lo legge chi ha READ
    assert dataset["_id"] == staging["_id"]
    assert _state(server, people["colleague"], dataset)["job_id"] == job_id
    # con solo READ non si lancia ne' si annulla
    assert _validate(server, people["colleague"], dataset).status.startswith("403")
    assert server.request(path=f"/bids_import/dataset/{dataset['_id']}/validate/cancel", method="POST",
                          user=people["colleague"]).status.startswith("403")
    # rilancio forzato sul dataset promosso
    assert _validate(server, people["uploader"], dataset, force="true").status == "200 OK"


def test_cancel(server, people, approved):
    staging = _staged(server, people)
    _validate(server, people["uploader"], staging)
    resp = server.request(path=f"/bids_import/dataset/{staging['_id']}/validate/cancel", method="POST",
                          user=people["uploader"])
    assert resp.status == "200 OK", resp.json
    assert _state(server, people["uploader"], staging)["status"] == "cancelled"


def test_cancel_by_job_id(server, people, approved):
    staging = _staged(server, people)
    _validate(server, people["uploader"], staging)
    resp = server.request(path=f"/bids_import/dataset/{staging['_id']}/validate/cancel", method="POST",
                          user=people["uploader"], params={"jobId": "0" * 24})
    assert resp.status.startswith("409"), resp.json
    assert _state(server, people["uploader"], staging)["status"] == "queued"
